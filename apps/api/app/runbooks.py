"""Approved, context-strict runbook suggestions. Never grants execution authority.

Vectors use local lexical feature hashing (64 dimensions), not semantic embeddings.
Only fingerprints and typed actions are retained; raw logs and manifests are absent.
"""
import copy
import hashlib
import json
import math
import re
import threading
import uuid
from datetime import datetime,timedelta,timezone
from aiops_actions import content_hash
from aiops_scrubber import scrub_text
from psycopg.types.json import Jsonb
from . import db
from .clusters import ClusterError


def now():return datetime.now(timezone.utc)


def signature(incident):
    evidence=incident['evidence'];owner=evidence.get('owner',{})
    if owner.get('status')!='available':raise ClusterError('runbook_owner_required',409)
    workload=owner['workload']
    images=sorted(c.get('image','') for c in evidence.get('pod',{}).get('spec',{}).get('containers',[]))
    if not images or not all(images):raise ClusterError('runbook_images_required',409)
    logs=scrub_text(json.dumps(evidence.get('logs',{}),sort_keys=True))[:20000].lower()
    # Normalize transient numbers/UUIDs, while exact image/scope guards remain separate.
    normalized=re.sub(r'\b[0-9a-f]{8}-[0-9a-f-]{27,}\b','<id>',logs)
    context={'cluster_id':incident['cluster_id'],'namespace':incident['namespace'],'kind':workload['kind'],'name':workload['name'],
             'signals':sorted(incident['signals']),'images':images,'pattern_hash':content_hash(normalized)}
    vector=[0.0]*64
    for token in re.findall(r'[a-z_]{2,40}',normalized+' '+str(context['signals'])):
        digest=hashlib.sha256(token.encode()).digest();vector[int.from_bytes(digest[:2],'big')%64]+=1 if digest[2]&1 else -1
    norm=math.sqrt(sum(v*v for v in vector)) or 1
    return context,[round(v/norm,8) for v in vector]


class MemoryRunbooks:
    def __init__(self):self.rows={};self.lock=threading.RLock()
    def get(self,key):
        with self.lock:return copy.deepcopy(self.rows.get(key))
    def apply(self,key,expected,document,vector):
        with self.lock:
            old=self.rows.get(key)
            if (old or {}).get('revision')!=expected:return False
            self.rows[key]=copy.deepcopy(document);return True
    def candidates(self,context,vector):
        with self.lock:return [copy.deepcopy(r) for r in self.rows.values() if r['context']==context][:20]


class PostgresRunbooks:
    def __init__(self,url):self.url=url
    def connection(self):
        db.ensure_schema(self.url)
        return db.connect(self.url)
    def get(self,key):
        with self.connection() as c:
            row=c.execute('SELECT document FROM runbooks WHERE id=%s',(key,)).fetchone()
            return row['document'] if row else None
    def apply(self,key,expected,document,vector):
        with self.connection() as c:
            if expected is None:
                row=c.execute('INSERT INTO runbooks(id, revision, document, embedding) VALUES (%s,%s,%s,%s::vector) ON CONFLICT DO NOTHING RETURNING id',
                    (key,document['revision'],Jsonb(document),json.dumps(vector))).fetchone()
            else:
                row=c.execute('UPDATE runbooks SET revision=%s,document=%s,embedding=%s::vector WHERE id=%s AND revision=%s RETURNING id',
                    (document['revision'],Jsonb(document),json.dumps(vector),key,expected)).fetchone()
            return row is not None
    def candidates(self,context,vector):
        with self.connection() as c:
            rows=c.execute("SELECT document FROM runbooks WHERE document->'context'=%s AND document->>'enabled'='true' ORDER BY embedding <=> %s::vector LIMIT 20",
                (Jsonb(context),json.dumps(vector))).fetchall()
            return [r['document'] for r in rows]


class RunbookService:
    def __init__(self,execution,incidents,store):self.execution,self.incidents,self.store=execution,incidents,store
    def source(self,source_id,user,require_healthy=True):
        service=self.execution;a=service.approvals.get(source_id);binding=a.doc().get('binding') or {}
        if a.status!='executed' or content_hash(a.doc())!=a.action_hash or binding.get('route') not in (None,'hotfix') or not binding.get('incident_id'):raise ClusterError('runbook_source_not_eligible',409)
        cfg=service.registry.get(binding['cluster_id'],user)
        if require_healthy and binding['registry_hash']!=content_hash(cfg.model_dump(mode='json')):raise ClusterError('runbook_configuration_changed',409)
        row=service.store.get(source_id)
        if not row or (require_healthy and (row.get('state')!='succeeded' or row.get('recovery',{}).get('verdict')!='healthy' or row.get('rollback'))):raise ClusterError('runbook_source_not_healthy',409)
        incident=self.incidents.get(binding['incident_id'])
        if not incident or incident['cluster_id']!=cfg.id or incident['namespace'] not in cfg.namespaces:raise ClusterError('runbook_incident_scope_mismatch',403)
        context,vector=signature(incident)
        for action in a.doc()['actions']:
            if any(action[k]!=context[k] for k in ('kind','name','namespace')):raise ClusterError('runbook_action_context_mismatch',409)
        return a,cfg,context,vector,row
    def propose(self,source_id,user,operation='save',runbook_id=None,ttl_days=30):
        if user.role!='admin':raise ClusterError('role_forbidden',403)
        if operation not in ('save','renew','disable','delete') or type(ttl_days) is not int or not 1<=ttl_days<=90:raise ClusterError('invalid_runbook_operation',422)
        source,cfg,context,vector,row=self.source(source_id,user,operation not in ('disable','delete'))
        key=runbook_id or source_id
        try:
            if str(uuid.UUID(key))!=key:raise ValueError()
        except (ValueError,TypeError,AttributeError):raise ClusterError('invalid_runbook_id',422) from None
        old=self.store.get(key)
        if (operation=='save' and old) or (operation!='save' and (not old or old.get('deleted') or old['source_execution']!=source_id)):raise ClusterError('runbook_revision_conflict',409)
        document={'id':key,'revision':(old or {}).get('revision',0)+1,'context':context,'source_execution':source_id,
                  'actions':source.doc()['actions'],'expires_at':(now()+timedelta(days=ttl_days)).isoformat(),
                  'enabled':operation not in ('disable','delete'),'deleted':operation=='delete','success_count':1,'failure_count':0}
        if operation=='delete':document['actions']=[]
        binding={'route':'runbook_save','cluster_id':cfg.id,'source_execution':source_id,'source_hash':source.action_hash,
                 'source_result_hash':content_hash(row),'registry_hash':content_hash(cfg.model_dump(mode='json')),
                 'operation':operation,'expected_revision':(old or {}).get('revision'),'document':document,'vector':vector}
        return self.execution.approvals.create(requested_by=user.username,role=user.role,environment=cfg.environment,actions=source.doc()['actions'],binding=binding)
    def execute(self,approval_id,digest,user):
        if user.role!='admin':raise ClusterError('role_forbidden',403)
        service=self.execution;a=service.approvals.get(approval_id);b=a.doc().get('binding') or {}
        if b.get('route')!='runbook_save' or a.action_hash!=digest:raise ClusterError('bound_runbook_approval_required',409)
        source,cfg,context,vector,row=self.source(b['source_execution'],user,b['operation'] not in ('disable','delete'))
        if source.action_hash!=b['source_hash'] or content_hash(row)!=b['source_result_hash'] or context!=b['document']['context'] or content_hash(cfg.model_dump(mode='json'))!=b['registry_hash']:raise ClusterError('runbook_source_changed',409)
        if datetime.fromisoformat(b['document']['expires_at'])<=now():raise ClusterError('runbook_expired',409)
        old=self.store.get(b['document']['id'])
        if (old or {}).get('revision')!=b['expected_revision']:raise ClusterError('runbook_revision_conflict',409)
        # Consume before durable CAS. A crash may require a fresh approval; never replay.
        service.approvals.consume(a.id,user=user.username,role=user.role,expected_hash=digest)
        if not self.store.apply(b['document']['id'],b['expected_revision'],b['document'],b['vector']):raise ClusterError('runbook_revision_conflict',409)
        service.audit.record(user.username,'runbook.'+b['operation'],b['document']['id'],{'approval_id':a.id,'revision':b['document']['revision']})
        return b['document']
    def suggestions(self,incident,user):
        cfg=self.execution.registry.get(incident['cluster_id'],user)
        if incident['namespace'] not in cfg.namespaces:raise ClusterError('namespace_forbidden',403)
        context,vector=signature(incident);result=[]
        for row in self.store.candidates(context,vector):
            if row['enabled'] and not row.get('deleted') and datetime.fromisoformat(row['expires_at'])>now():
                # Source may have been rolled back after storage. Never suggest stale success.
                try:self.source(row['source_execution'],user)
                except Exception:continue
                result.append({**row,'requires_new_proposal_and_approval':True,'differences':[], 'matching':'exact context and normalized log pattern; lexical vector ranking'})
        self.execution.audit.record(user.username,'runbook.suggestions_read',incident['id'],{'count':len(result)})
        return result
