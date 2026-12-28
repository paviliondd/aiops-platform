"""Content-bound single-action Kubernetes execution through the isolated runner.

Temporal dispatch is separate from approval. Duplicate activity invocation never repeats
an external write: a durable claim is retained even on unknown outcomes.
"""
from __future__ import annotations
import base64
import copy
import json
import os
import re
import tempfile
import threading
from pathlib import Path
from datetime import datetime, timezone

from aiops_actions import build_argv, content_hash, parse_action
from aiops_scrubber import scrub_text
from aiops_sandbox.runner import SandboxSpec, run_sandbox

from . import db
from .approvals import _policy_input
from .clusters import ClusterError, KubeReader, gitops_owner, short_token
from .ownership import check_incident_target
from .revisions import resolve_revision
from .explorer import containers


def target_identity(obj):
    meta = obj["metadata"]
    # Status and unrelated controller annotations change frequently; protect the spec,
    # then bind current resourceVersion at the actual mutation.
    return {"uid": meta["uid"], "spec_hash": content_hash(obj["spec"])}


RESTART_ANNOTATION = "kubectl.kubernetes.io/restartedAt"


def restart_patch(parsed, current, restart_at):
    if parsed.kind == 'Deployment':
        if current['spec'].get('paused') or current['spec'].get('replicas', 1) == 0:
            raise ClusterError('restart_target_not_running', 409)
    else:
        strategy = current['spec'].get('updateStrategy', {})
        if strategy.get('type', 'RollingUpdate') != 'RollingUpdate':
            raise ClusterError('restart_strategy_not_supported', 409)
        if parsed.kind == 'StatefulSet' and (current['spec'].get('replicas', 1) == 0 or strategy.get('rollingUpdate', {}).get('partition', 0) != 0):
            raise ClusterError('restart_partition_or_zero_replicas', 409)
        if parsed.kind == 'DaemonSet' and current.get('status', {}).get('desiredNumberScheduled', 0) <= 0:
            raise ClusterError('restart_daemonset_no_nodes', 409)
    try:
        if not isinstance(restart_at, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z", restart_at):
            raise ValueError()
        datetime.strptime(restart_at, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError:
        raise ClusterError("restart_preview_required", 409) from None
    return {"metadata": {"uid": current['metadata']['uid'], "resourceVersion": current['metadata']['resourceVersion']},
            "spec": {"template": {"metadata": {"annotations": {RESTART_ANNOTATION: restart_at}}}}}


def restart_spec(current, restart_at):
    spec = copy.deepcopy(current['spec'])
    spec['template'].setdefault('metadata', {}).setdefault('annotations', {})[RESTART_ANNOTATION] = restart_at
    return spec


def undo_patch(parsed, current, template):
    if parsed.kind != 'Deployment' or parsed.to_revision is None or not isinstance(template, dict) or not template.get('spec', {}).get('containers'):
        raise ClusterError('bound_revision_template_required', 409)
    return [{'op': 'test', 'path': '/metadata/uid', 'value': current['metadata']['uid']},
            {'op': 'test', 'path': '/metadata/resourceVersion', 'value': current['metadata']['resourceVersion']},
            {'op': 'replace', 'path': '/spec/template', 'value': template}]


def undo_args(parsed, current, template):
    return ('-n', parsed.namespace, 'patch', f'deployment/{parsed.name}', '--type=json', '--patch-file=/input/proposed.json')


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
    def claim_rollback(self, key, value):
        """True for exactly one caller."""
        with self.lock:
            row = self.rows.get(key)
            if row is None or row.get("rollback"): return False
            row["rollback"] = copy.deepcopy(value)
            return True
    def unverified(self, before, limit=20):
        """Successful executions claimed before a time that have no verdict yet, or a bad one whose approved undo step never started."""
        with self.lock:
            return [copy.deepcopy(r) for r in self.rows.values()
                    if r.get("state") == "succeeded" and (not r.get("recovery") or (r["recovery"].get("verdict") == "degraded" and r.get("after") and not r.get("rollback"))) and r.get("claimed_at", "") <= before.isoformat()][:limit]
    def runbook_counts(self, key, revision):
        with self.lock:
            rows=[r for r in self.rows.values() if r.get('runbook_origin',{}).get('id')==key and r['runbook_origin'].get('revision')==revision]
            success=sum(r.get('state')=='succeeded' and r.get('recovery',{}).get('verdict')=='healthy' and not r.get('rollback') for r in rows)
            failure=sum(r.get('state')=='failed' or r.get('recovery',{}).get('verdict')=='degraded' or bool(r.get('rollback')) for r in rows)
            return {'success':success,'failure':failure,'total':len(rows)}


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
    def claim_rollback(self, key, value):
        with self.conn() as c:
            return bool(c.execute("UPDATE executions SET document=document || jsonb_build_object('rollback',%s::jsonb) WHERE approval_id=%s "
                                  "AND COALESCE(document->'rollback','null'::jsonb)='null'::jsonb RETURNING approval_id",(json.dumps(value),key)).fetchone())
    def unverified(self, before, limit=20):
        with self.conn() as c:
            rows=c.execute("SELECT document FROM executions WHERE document->>'state'='succeeded' AND (document->'recovery' IS NULL "
                           "OR (document->'recovery'->>'verdict'='degraded' AND document->'after' IS NOT NULL AND document->'rollback' IS NULL)) "
                           "AND document->>'claimed_at'<=%s ORDER BY document->>'claimed_at' LIMIT %s",(before.isoformat(),limit)).fetchall()
            return [r["document"] for r in rows]
    def runbook_counts(self, key, revision):
        with self.conn() as c:
            return c.execute("""SELECT count(*) AS total,
                count(*) FILTER (WHERE state='succeeded' AND verdict='healthy' AND NOT rolled_back) AS success,
                count(*) FILTER (WHERE state='failed' OR verdict='degraded' OR rolled_back) AS failure
                FROM (SELECT document->>'state' AS state,document->'recovery'->>'verdict' AS verdict,
                    COALESCE(document->'rollback','null'::jsonb) NOT IN ('null'::jsonb,'{}'::jsonb,'false'::jsonb) AS rolled_back
                    FROM executions WHERE document->'runbook_origin'->>'id'=%s
                    AND document->'runbook_origin'->>'revision'=%s) AS outcomes""",(key,str(revision))).fetchone()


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

    def preview(self, action, current, rollback_template=None):
        parsed=parse_action(action)
        if parsed.type not in {"scale","patch_resource","rollout_restart","rollout_undo"}:
            # Reject any future action until its concrete preview is implemented.
            raise ClusterError("preview_action_not_supported",422)
        proposed=copy.deepcopy(current)
        proposed.pop("status",None)
        proposed["metadata"].pop("managedFields",None)
        if parsed.type == 'rollout_undo':
            undo_patch(parsed, current, rollback_template)
            proposed['spec']['template'] = copy.deepcopy(rollback_template)
        elif parsed.type == 'rollout_restart':
            restart_at = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
            patch = restart_patch(parsed, current, restart_at)
            proposed['spec'] = restart_spec(current, restart_at)
        elif parsed.type == 'scale': proposed['spec']['replicas']=parsed.replicas
        else:
            updates={c.name:c.model_dump(mode='json',exclude_none=True)['resources'] for c in parsed.patch.spec.template.spec.containers}
            known={c['name'] for c in proposed['spec']['template']['spec']['containers']}
            if not set(updates).issubset(known): raise ClusterError('container_not_found',422)
            for container in proposed['spec']['template']['spec']['containers']:
                if container['name'] in updates:
                    resources=container.setdefault('resources',{})
                    for key,value in updates[container['name']].items(): resources.setdefault(key,{}).update(value)
        if parsed.type == 'rollout_undo':
            validation = self.command(undo_args(parsed, current, rollback_template) + ('--dry-run=server', '-o', 'name'), undo_patch(parsed, current, rollback_template))
        elif parsed.type == 'rollout_restart':
            validation = self.command(("-n", parsed.namespace, "patch", f"{parsed.kind.lower()}/{parsed.name}",
                                       "--type=merge", "--dry-run=server", "-o", "name", "-p", json.dumps(patch)))
        else:
            validation=self.command(("apply","--dry-run=server","-f","/input/proposed.json"),proposed)
        if validation['timed_out'] or validation['exit_code'] != 0: raise ClusterError('server_dry_run_failed',409)
        diff=self.command(("diff","-f","/input/proposed.json"),proposed)
        if diff['timed_out'] or diff['exit_code'] not in (0,1): raise ClusterError('server_diff_failed',409)
        # kubectl diff can print unchanged env/annotations in context lines.
        # Never persist its raw body, even for a resources-only proposal.
        validation = {**validation, 'stdout': 'Server dry-run accepted', 'stderr': ''}
        diff = {**diff, 'stderr': '', 'stdout': json.dumps({
            'change': parsed.model_dump(mode='json', exclude_none=True),
            'before_spec_hash': content_hash(current['spec']),
            'after_spec_hash': content_hash(proposed['spec']),
            'containers_before': containers(current), 'containers_after': containers(proposed),
            'replicas_before': current['spec'].get('replicas'), 'replicas_after': proposed['spec'].get('replicas'),
            'omitted': 'Raw server diff withheld: env, commands, volumes, arbitrary metadata; review exact hashes'})}
        return {"dry_run":validation,"diff":diff,"proposed_spec_hash":content_hash(proposed['spec']),
                **({"restart_at": restart_at} if parsed.type == 'rollout_restart' else {})}

    def mutate(self, action, current, preview=None, rollback_template=None):
        parsed=parse_action(action)
        # Guard the update with server-side optimistic concurrency. The approved
        # action remains the source of intent; this wrapper adds only preconditions.
        if parsed.type == 'rollout_undo':
            patch = undo_patch(parsed, current, rollback_template)
            proposed = copy.deepcopy(current['spec']); proposed['template'] = rollback_template
            if not isinstance(preview, dict) or content_hash(proposed) != preview.get('proposed_spec_hash'):
                raise ClusterError('undo_preview_changed', 409)
            result = self.command(undo_args(parsed, current, rollback_template), patch)
            return {**result, 'stdout': 'Revision template patch accepted' if result['exit_code'] == 0 and not result['timed_out'] else '',
                    'stderr': 'Review Kubernetes outcome; raw template diagnostics withheld' if result['exit_code'] != 0 or result['timed_out'] else ''}
        elif parsed.type == 'rollout_restart':
            if not isinstance(preview, dict):
                raise ClusterError('restart_preview_required', 409)
            restart_at = preview.get('restart_at')
            patch = restart_patch(parsed, current, restart_at)
            if content_hash(restart_spec(current, restart_at)) != preview.get('proposed_spec_hash'):
                raise ClusterError('restart_preview_changed', 409)
            args = ["-n", parsed.namespace, "patch", f"{parsed.kind.lower()}/{parsed.name}", "--type=merge", "-p", json.dumps(patch)]
        elif parsed.type == 'scale':
            args=build_argv(parsed)[1:]+["--resource-version="+current['metadata']['resourceVersion']]
        elif parsed.type == 'patch_resource':
            args=build_argv(parsed)[1:]
            patch=json.loads(args[-1]);patch['metadata']={'uid':current['metadata']['uid'],'resourceVersion':current['metadata']['resourceVersion']}
            args[-1]=json.dumps(patch)
        else: raise ClusterError('execution_action_not_supported',422)
        return self.command(tuple(args))


class ExecutionService:
    def __init__(self, approvals, registry, store, audit, sandbox_factory=SandboxKube, reader_factory=KubeReader, incidents=None):
        self.incidents=incidents
        self.approvals,self.registry,self.store,self.audit=approvals,registry,store,audit
        self.sandbox_factory,self.reader_factory=sandbox_factory,reader_factory

    def propose(self, cluster_id, action, user, incident_id=None, runbook_origin=None, incident_evidence=None, auto_rollback=False):
        cfg=self.registry.get(cluster_id,user)
        parsed=parse_action(action)
        reader=self.reader_factory(cfg);reader.namespace(parsed.namespace)
        current=reader.workload(parsed.namespace,parsed.kind,parsed.name)
        if incident_evidence is not None:
            check_incident_target(incident_evidence, current, parsed.kind, parsed.name)
        if gitops_owner(current) or (incident_evidence or {}).get("gitops"):
            raise ClusterError("gitops_requires_pr", 409)
        revision = None
        sandbox = self.sandbox_factory(cfg)
        if parsed.type == 'rollout_undo':
            revision, template = resolve_revision(reader, parsed, current)
            preview = sandbox.preview(action, current, rollback_template=template)
        else:
            preview = sandbox.preview(action, current)
        binding={"cluster_id":cfg.id,"registry_hash":content_hash(cfg.model_dump(mode='json')),
                 "target":target_identity(current),"preview":preview,
                 "snapshot":{'kind':parsed.kind,'namespace':parsed.namespace,'name':parsed.name,
                             'replicas':current['spec'].get('replicas'),
                             'resources':[{"name":c['name'],"resources":c.get('resources',{})} for c in current['spec']['template']['spec']['containers']]}}
        if incident_id is not None: binding['incident_id'] = incident_id
        if runbook_origin is not None: binding['runbook_origin'] = runbook_origin
        if revision is not None: binding['revision'] = revision
        if auto_rollback:
            from .recovery import plan_rollback
            undo = plan_rollback(action, current, binding['snapshot'])
            if undo is None: raise ClusterError('no_exact_inverse', 422)
            decision = self.approvals.policy(_policy_input(cfg.environment, user.username, user.role, undo['action']))
            if not decision.allow: raise ClusterError('rollback_denied_by_policy', 403)
            binding['rollback'] = undo
        # No raw manifest/env values in approval storage.
        a=self.approvals.create(requested_by=user.username,role=user.role,environment=cfg.environment,actions=[action],binding=binding)
        return a

    def execute(self, approval_id, expected_hash, user):
        a=self.approvals.get(approval_id)
        binding=a.doc().get('binding')
        if not binding or not expected_hash or expected_hash != a.action_hash:
            raise ClusterError('bound_approval_required',409)
        if binding.get('route') not in (None,'hotfix'):raise ClusterError('use_gitops_execution',409)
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
        template = None
        if parsed.type == 'rollout_undo':
            revision, template = resolve_revision(reader, parsed, current)
            if revision != binding.get('revision'):
                raise ClusterError('revision_changed', 409)
        doc={'approval_id':a.id,'cluster_id':cfg.id,'state':'claimed','snapshot':binding['snapshot'],
             'claimed_at':datetime.now(timezone.utc).isoformat(),'executed_by':{'username':user.username,'role':user.role},'result':None}
        if binding.get('runbook_origin'):doc['runbook_origin']=binding['runbook_origin']
        if not self.store.claim(a.id,doc): raise ClusterError('execution_already_claimed',409)
        try:
            # Rechecks hash, approval TTL, votes and OPA and consumes once before any write.
            self.approvals.consume(a.id,user=user.username,role=user.role,expected_hash=expected_hash)
            self.audit.record(user.username,'execution.started',a.id,{'cluster_id':cfg.id,'target':binding['target']})
            doc['state']='running';self.store.save(a.id,doc)
            sandbox = self.sandbox_factory(cfg)
            if parsed.type == 'rollout_undo':
                result = sandbox.mutate(action, current, preview=binding['preview'], rollback_template=template)
            elif parsed.type == 'rollout_restart':
                result = sandbox.mutate(action, current, preview=binding['preview'])
            else:
                result = sandbox.mutate(action, current)
            doc['result']=result
            doc['state']='unknown' if result['timed_out'] else ('succeeded' if result['exit_code']==0 else 'failed')
            if doc['state']=='succeeded' and binding.get('rollback'):
                # What this change left behind. The undo step runs only while the workload is still exactly this.
                try: doc['after']=target_identity(reader.workload(parsed.namespace,parsed.kind,parsed.name))
                except ClusterError: doc['after']=None
            self.store.save(a.id,doc)
            self.audit.record(user.username,'execution.'+doc['state'],a.id,{'cluster_id':cfg.id,'exit_code':result['exit_code']})
            return doc
        except Exception:
            doc['state']='unknown';self.store.save(a.id,doc)
            self.audit.record(user.username,'execution.unknown',a.id,{'cluster_id':cfg.id})
            raise ClusterError('execution_unknown_do_not_retry',409) from None
