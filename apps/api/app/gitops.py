"""Content-bound GitHub PRs for allowlisted JSON Kubernetes manifests.

No shell/git commands, no main-branch writes, no cluster mutation, no raw manifests in DB.
"""
import base64
import copy
import json
import os
import re
from datetime import datetime,timezone
from pathlib import PurePosixPath
from urllib.parse import quote,urlsplit
import httpx
from aiops_actions import parse_action,content_hash
from aiops_scrubber import scrub_text
from .clusters import ClusterError,KubeReader
from .execution import target_identity
from .ownership import check_incident_target
from .explorer import containers


def targets(raw):
    try:
        rows=json.loads(raw)
        if not isinstance(rows,list) or len(rows)>100:raise ValueError()
        result={}
        for row in rows:
            if set(row)!={'id','cluster_id','namespace','kind','name','path','base_branch'}:raise ValueError()
            if not all(isinstance(v,str) for v in row.values()):raise ValueError()
            parse_action({'type':'scale','kind':row['kind'],'namespace':row['namespace'],'name':row['name'],'replicas':1})
            if row['kind']!='Deployment' or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}',row['id']) or row['id'] in result:raise ValueError()
            path=PurePosixPath(row['path'])
            if path.is_absolute() or '..' in path.parts or str(path)!=row['path'] or not row['path'].endswith('.json') or len(row['path'])>250:raise ValueError()
            branch=row['base_branch']
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}',branch) or '..' in branch or '//' in branch or branch.endswith('/'):raise ValueError()
            result[row['id']]=row
        return result
    except Exception:raise ClusterError('invalid_gitops_targets',503) from None


class GitHub:
    def __init__(self,repository,token_env='GITHUB_APP_TOKEN',transport=None,env=None):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository):raise ClusterError('gitops_not_configured',503)
        if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}',token_env):raise ClusterError('gitops_not_configured',503)
        self.repository,self.token_env,self.env=repository,token_env,os.environ if env is None else env
        self.client=httpx.Client(timeout=15,trust_env=False,follow_redirects=False,transport=transport)

    def request(self,method,path,body=None):
        token=self.env.get(self.token_env)
        if not token:raise ClusterError('github_credential_not_configured',503)
        try:
            with self.client.stream(method,'https://api.github.com/repos/'+self.repository+path,
                   headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'},json=body) as response:
                if response.status_code>=300:raise ValueError()
                data=bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data)>400000:raise ValueError()
            return json.loads(data)
        except Exception:raise ClusterError('github_request_failed',502) from None

    def read(self,target):
        head=self.request('GET','/git/ref/heads/'+quote(target['base_branch'],safe=''))['object']['sha']
        item=self.request('GET','/contents/'+quote(target['path'],safe='/')+'?ref='+quote(head,safe=''))
        if item.get('type')!='file' or item.get('encoding')!='base64' or not re.fullmatch(r'[0-9a-f]{40,64}',head):raise ClusterError('gitops_manifest_invalid',409)
        try:
            raw=base64.b64decode(item['content'],validate=False)
            if len(raw)>64000:raise ValueError()
            document=json.loads(raw)
            if not isinstance(document,dict):raise ValueError()
            serialized=json.dumps(document)
            if scrub_text(serialized)!=serialized:raise ValueError()
            for container in document['spec']['template']['spec']['containers']:
                for env in container.get('env',[]):
                    if 'value' in env and re.search(r'PASS|SECRET|TOKEN|CREDENTIAL|API.?KEY',env.get('name',''),re.I):raise ValueError()
            if not re.fullmatch(r'[0-9a-f]{40,64}',item['sha']):raise ValueError()
        except Exception:raise ClusterError('gitops_manifest_invalid_or_sensitive',409) from None
        return {'base_commit':head,'file_sha':item['sha'],'content_hash':content_hash(document)},document

    def create_pr(self,target,source,document,approval,incident_url,rca):
        branch='codex/aiops-'+approval.id
        self.request('POST','/git/refs',{'ref':'refs/heads/'+branch,'sha':source['base_commit']})
        self.request('PUT','/contents/'+quote(target['path'],safe='/'),{'message':'AIOps approved change '+approval.id,'branch':branch,'sha':source['file_sha'],
            'content':base64.b64encode((json.dumps(document,indent=2)+'\n').encode()).decode()})
        # RCA is untrusted; indent every line so it cannot inject links or HTML.
        explanation='\n'.join('    '+line for line in scrub_text(rca).splitlines())
        pr=self.request('POST','/pulls',{'title':'AIOps: approved '+approval.doc()['actions'][0]['type']+' for '+target['name'],
            'head':branch,'base':target['base_branch'],'body':'Incident: '+incident_url+'\n\nApproval hash: '+approval.action_hash+'\n\nRCA (untrusted evidence summary):\n\n'+explanation+'\n\nNo cluster mutation or auto-merge was requested.'})
        number=pr.get('number');link=pr.get('html_url')
        if type(number) is not int or number<=0 or link!=f'https://github.com/{self.repository}/pull/{number}':raise ClusterError('github_pr_response_invalid',502)
        return {'branch':branch,'number':number,'url':link}


def apply_action(action,document,target):
    parsed=parse_action(action)
    if parsed.type not in ('scale','patch_resource') or parsed.kind!='Deployment':raise ClusterError('gitops_action_not_supported',422)
    if any(getattr(parsed,k)!=target[k] for k in ('kind','namespace','name')):raise ClusterError('gitops_target_mismatch',409)
    if document.get('kind')!=target['kind'] or document.get('metadata',{}).get('namespace')!=target['namespace'] or document.get('metadata',{}).get('name')!=target['name']:raise ClusterError('gitops_manifest_target_mismatch',409)
    proposed=copy.deepcopy(document)
    if parsed.type=='scale':proposed['spec']['replicas']=parsed.replicas
    else:
        updates={c.name:c.resources.model_dump(mode='json',exclude_none=True) for c in parsed.patch.spec.template.spec.containers}
        existing={c['name'] for c in proposed['spec']['template']['spec']['containers']}
        if not set(updates)<=existing:raise ClusterError('container_not_found',422)
        for container in proposed['spec']['template']['spec']['containers']:
            for category,value in updates.get(container['name'],{}).items():container.setdefault('resources',{}).setdefault(category,{}).update(value)
    return proposed


class GitOpsService:
    def __init__(self,approvals,registry,store,audit,github,target_map,public_url,reader_factory=KubeReader):
        origin=urlsplit(public_url)
        if origin.scheme!='https' or not origin.hostname or origin.username or origin.password or origin.path not in ('','/') or origin.query or origin.fragment:raise ClusterError('public_url_not_configured',503)
        self.approvals,self.registry,self.store,self.audit=approvals,registry,store,audit
        self.github,self.targets,self.public_url,self.reader_factory=github,target_map,public_url.rstrip('/'),reader_factory

    def propose(self,target_id,action,incident,user):
        target=self.targets.get(target_id)
        if not target:raise ClusterError('gitops_target_not_found',404)
        cfg=self.registry.get(target['cluster_id'],user)
        if user.role not in ('operator','approver','admin'):raise ClusterError('role_forbidden',403)
        if incident['cluster_id']!=cfg.id or incident['namespace']!=target['namespace']:raise ClusterError('incident_proposal_scope_mismatch',409)
        reader=self.reader_factory(cfg);reader.namespace(target['namespace'])
        current=reader.workload(target['namespace'],target['kind'],target['name'])
        check_incident_target(incident.get("evidence", {}), current, target["kind"], target["name"])
        source,document=self.github.read(target);proposed=apply_action(action,document,target)
        binding={'route':'gitops_pr','cluster_id':cfg.id,'registry_hash':content_hash(cfg.model_dump(mode='json')),'target':target_identity(current),
                 'incident_id':incident['id'],'gitops_target_id':target_id,'target_config_hash':content_hash(target), 'repository':self.github.repository,'public_url':self.public_url,
                 'source':source,'proposed_hash':content_hash(proposed),'preview':{'validation':'JSON syntax and typed patch only; no Kubernetes dry-run',
                 'before_hash':content_hash(document),'after_hash':content_hash(proposed),'containers_before':containers(document),'containers_after':containers(proposed),
                 'replicas_before':document['spec'].get('replicas'),'replicas_after':proposed['spec'].get('replicas')},
                 'rca':scrub_text(json.dumps(incident.get('plan') or {'root_cause':'RCA not available'},ensure_ascii=False))[:4000]}
        return self.approvals.create(requested_by=user.username,role=user.role,environment=cfg.environment,actions=[action],binding=binding)

    def execute(self,approval_id,expected_hash,user):
        a=self.approvals.get(approval_id);binding=a.doc().get('binding',{})
        if binding.get('route')!='gitops_pr' or a.action_hash!=expected_hash:raise ClusterError('bound_gitops_approval_required',409)
        cfg=self.registry.get(binding['cluster_id'],user)
        if user.role not in ('approver','admin'):raise ClusterError('role_forbidden',403)
        self.approvals._require_open(a,datetime.now(timezone.utc),expect='approved')
        target=self.targets.get(binding['gitops_target_id'])
        if binding.get('public_url')!=self.public_url:raise ClusterError('gitops_configuration_changed',409)
        if not target or content_hash(target)!=binding['target_config_hash'] or self.github.repository!=binding['repository'] or content_hash(cfg.model_dump(mode='json'))!=binding['registry_hash']:raise ClusterError('gitops_configuration_changed',409)
        reader=self.reader_factory(cfg);reader.namespace(target['namespace']);current=reader.workload(target['namespace'],target['kind'],target['name'])
        if target_identity(current)!=binding['target']:raise ClusterError('target_changed',409)
        source,document=self.github.read(target)
        proposed=apply_action(a.doc()['actions'][0],document,target)
        if source!=binding['source'] or content_hash(proposed)!=binding['proposed_hash']:raise ClusterError('gitops_source_changed',409)
        row={'approval_id':a.id,'cluster_id':cfg.id,'state':'claimed','result':None,'route':'gitops_pr','branch':'codex/aiops-'+a.id}
        if not self.store.claim(a.id,row):raise ClusterError('execution_already_claimed',409)
        try:
            self.approvals.consume(a.id,user=user.username,role=user.role,expected_hash=expected_hash)
            self.audit.record(user.username,'gitops.pr_started',a.id,{'repository':self.github.repository,'base_commit':source['base_commit']})
            row['result']=self.github.create_pr(target,source,proposed,a,self.public_url+'/incidents#'+quote(binding['incident_id'],safe=''),binding['rca'])
            row['state']='succeeded';self.store.save(a.id,row)
            self.audit.record(user.username,'gitops.pr_created',a.id,{'repository':self.github.repository,'number':row['result']['number']})
            return row
        except Exception:
            row['state']='unknown';self.store.save(a.id,row)
            self.audit.record(user.username,'gitops.pr_unknown',a.id,{'repository':self.github.repository,'branch':row['branch']})
            raise ClusterError('gitops_outcome_unknown_do_not_retry',409) from None
