"""Content-bound single-action Kubernetes execution through the isolated runner.

Temporal dispatch is separate from approval. Duplicate activity invocation never repeats
an external write: a durable claim is retained even on unknown outcomes.
"""
from __future__ import annotations
import base64
import copy
import json
import os
import tempfile
import threading
from pathlib import Path
from datetime import datetime, timezone

from aiops_actions import build_argv, content_hash, parse_action
from aiops_scrubber import scrub_text
from aiops_sandbox.runner import SandboxSpec, run_sandbox

from . import db
from .clusters import ClusterError, KubeReader, gitops_owner, short_token


def target_identity(obj):
    meta = obj["metadata"]
    # Status and unrelated controller annotations change frequently; protect the spec,
    # then bind current resourceVersion at the actual mutation.
    return {"uid": meta["uid"], "spec_hash": content_hash(obj["spec"])}


class MemoryExecutionStore:
    def __init__(self): self.rows, self.lock = {}, threading.RLock()
    def claim(self, key, document):
        with self.lock:
            if key in self.rows: return False
            self.rows[key] = copy.deepcopy(document)
            return True
    def save(self, key, document):
        with self.lock: self.rows[key] = copy.deepcopy(document)
    def get(self, key):
        with self.lock: return copy.deepcopy(self.rows.get(key))


class PostgresExecutionStore:
    def __init__(self, url): self.url = url
    def conn(self):
        db.ensure_schema(self.url)
        return db.connect(self.url)
    def claim(self, key, document):
        with self.conn() as c:
            return bool(c.execute("INSERT INTO executions (approval_id,document) VALUES (%s,%s::jsonb) ON CONFLICT DO NOTHING RETURNING approval_id", (key,json.dumps(document))).fetchone())
    def save(self, key, document):
        with self.conn() as c:
            c.execute("UPDATE executions SET document=%s::jsonb WHERE approval_id=%s", (json.dumps(document),key))
    def get(self, key):
        with self.conn() as c:
            row=c.execute("SELECT document FROM executions WHERE approval_id=%s",(key,)).fetchone()
            return row["document"] if row else None


class SandboxKube:
    def __init__(self, cfg, run=run_sandbox): self.cfg,self.run = cfg,run

    def command(self, args, manifest=None):
        if not self.cfg.write_token_file or not self.cfg.sandbox_server:
            raise ClusterError("execution_not_configured",503)
        token = short_token(self.cfg.write_token_file)
        # Created only for the lifetime of this container; never return/log config.
        with tempfile.TemporaryDirectory(prefix="aiops-input-") as folder:
            directory=Path(folder); os.chmod(directory,0o700)
            config={"apiVersion":"v1","kind":"Config","clusters":[{"name":"target","cluster":{
                "server":self.cfg.sandbox_server, "certificate-authority-data":base64.b64encode(Path(self.cfg.ca_file).read_bytes()).decode()}}],
                "contexts":[{"name":"target","context":{"cluster":"target","user":"runner"}}],"current-context":"target",
                "users":[{"name":"runner","user":{"token":token}}]}
            path=directory/'config.json';path.write_text(json.dumps(config));path.chmod(0o644)
            if manifest is not None:
                (directory/'proposed.json').write_text(json.dumps(manifest))
                (directory/'proposed.json').chmod(0o644)
            spec=SandboxSpec(tool="kubectl",args=("--kubeconfig=/input/config.json","--request-timeout=20s",*args),
                             network="egress-proxy",proxy_url=self.cfg.sandbox_proxy,timeout_s=45,mounts_ro=((str(path),"/input/config.json"),) + (((str(directory/"proposed.json"),"/input/proposed.json"),) if manifest is not None else ()))
            result=self.run(spec)
            return {"exit_code":result.exit_code,"stdout":scrub_text(result.stdout),"stderr":scrub_text(result.stderr),"timed_out":result.timed_out}

    def preview(self, action, current):
        parsed=parse_action(action)
        if parsed.type not in {"scale","patch_resource"}:
            # Restart/undo may hide changes; do not pretend to have a concrete diff.
            raise ClusterError("preview_action_not_supported",422)
        proposed=copy.deepcopy(current)
        proposed.pop("status",None)
        proposed["metadata"].pop("managedFields",None)
        if parsed.type == 'scale': proposed['spec']['replicas']=parsed.replicas
        else:
            updates={c.name:c.model_dump(mode='json',exclude_none=True)['resources'] for c in parsed.patch.spec.template.spec.containers}
            known={c['name'] for c in proposed['spec']['template']['spec']['containers']}
            if not set(updates).issubset(known): raise ClusterError('container_not_found',422)
            for container in proposed['spec']['template']['spec']['containers']:
                if container['name'] in updates:
                    resources=container.setdefault('resources',{})
                    for key,value in updates[container['name']].items(): resources.setdefault(key,{}).update(value)
        validation=self.command(("apply","--dry-run=server","-f","/input/proposed.json"),proposed)
        if validation['exit_code'] != 0: raise ClusterError('server_dry_run_failed',409)
        diff=self.command(("diff","-f","/input/proposed.json"),proposed)
        if diff['exit_code'] not in (0,1): raise ClusterError('server_diff_failed',409)
        return {"dry_run":validation,"diff":diff,"proposed_spec_hash":content_hash(proposed['spec'])}

    def mutate(self, action, current):
        parsed=parse_action(action)
        # Guard the update with server-side optimistic concurrency. The approved
        # action remains the source of intent; this wrapper adds only preconditions.
        if parsed.type == 'scale':
            args=build_argv(parsed)[1:]+["--resource-version="+current['metadata']['resourceVersion']]
        elif parsed.type == 'patch_resource':
            args=build_argv(parsed)[1:]
            patch=json.loads(args[-1]);patch['metadata']={'uid':current['metadata']['uid'],'resourceVersion':current['metadata']['resourceVersion']}
            args[-1]=json.dumps(patch)
        else: raise ClusterError('execution_action_not_supported',422)
        return self.command(tuple(args))


class ExecutionService:
    def __init__(self, approvals, registry, store, audit, sandbox_factory=SandboxKube, reader_factory=KubeReader):
        self.approvals,self.registry,self.store,self.audit=approvals,registry,store,audit
        self.sandbox_factory,self.reader_factory=sandbox_factory,reader_factory

    def propose(self, cluster_id, action, user):
        cfg=self.registry.get(cluster_id,user)
        parsed=parse_action(action)
        reader=self.reader_factory(cfg);reader.namespace(parsed.namespace)
        current=reader.workload(parsed.namespace,parsed.kind,parsed.name)
        if gitops_owner(current): raise ClusterError('gitops_requires_pr',409)
        preview=self.sandbox_factory(cfg).preview(action,current)
        binding={"cluster_id":cfg.id,"registry_hash":content_hash(cfg.model_dump(mode='json')),
                 "target":target_identity(current),"preview":preview,
                 "snapshot":{'kind':parsed.kind,'namespace':parsed.namespace,'name':parsed.name,
                             'replicas':current['spec'].get('replicas'),
                             'resources':[{"name":c['name'],"resources":c.get('resources',{})} for c in current['spec']['template']['spec']['containers']]}}
        # No raw manifest/env values in approval storage.
        a=self.approvals.create(requested_by=user.username,role=user.role,environment=cfg.environment,actions=[action],binding=binding)
        return a

    def execute(self, approval_id, expected_hash, user):
        a=self.approvals.get(approval_id)
        binding=a.doc().get('binding')
        if not binding or not expected_hash or expected_hash != a.action_hash:
            raise ClusterError('bound_approval_required',409)
        cfg=self.registry.get(binding['cluster_id'],user)
        if content_hash(cfg.model_dump(mode='json')) != binding['registry_hash'] or cfg.environment != a.environment:
            raise ClusterError('cluster_configuration_changed',409)
        if user.role not in ('approver','admin'): raise ClusterError('role_forbidden',403)
        self.approvals._require_open(a,datetime.now(timezone.utc),expect='approved')
        action=a.doc()['actions'][0];parsed=parse_action(action)
        reader=self.reader_factory(cfg);reader.namespace(parsed.namespace)
        current=reader.workload(parsed.namespace,parsed.kind,parsed.name)
        if target_identity(current) != binding['target']: raise ClusterError('target_changed',409)
        if gitops_owner(current): raise ClusterError('gitops_requires_pr',409)
        doc={'approval_id':a.id,'cluster_id':cfg.id,'state':'claimed','snapshot':binding['snapshot'],
             'claimed_at':datetime.now(timezone.utc).isoformat(),'result':None}
        if not self.store.claim(a.id,doc): raise ClusterError('execution_already_claimed',409)
        try:
            # Rechecks hash, approval TTL, votes and OPA and consumes once before any write.
            self.approvals.consume(a.id,user=user.username,role=user.role,expected_hash=expected_hash)
            self.audit.record(user.username,'execution.started',a.id,{'cluster_id':cfg.id,'target':binding['target']})
            doc['state']='running';self.store.save(a.id,doc)
            result=self.sandbox_factory(cfg).mutate(action,current)
            doc['result']=result
            doc['state']='unknown' if result['timed_out'] else ('succeeded' if result['exit_code']==0 else 'failed')
            self.store.save(a.id,doc)
            self.audit.record(user.username,'execution.'+doc['state'],a.id,{'cluster_id':cfg.id,'exit_code':result['exit_code']})
            return doc
        except Exception:
            doc['state']='unknown';self.store.save(a.id,doc)
            self.audit.record(user.username,'execution.unknown',a.id,{'cluster_id':cfg.id})
            raise ClusterError('execution_unknown_do_not_retry',409) from None
