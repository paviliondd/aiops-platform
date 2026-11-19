"""Exact retained revision undo verification for the dedicated local kind lab; never targets the VPS."""
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from app.approvals import ApprovalService, PostgresApprovalStore
from app.audit import AuditService, PostgresAuditStore
from app.clusters import Registry, KubeReader
from app.execution import ExecutionService, PostgresExecutionStore
from app.policy import PolicyClient

ROOT = Path(__file__).resolve().parents[1]
URL = 'postgresql://aiops:aiops_dev_only@localhost:5432/aiops'
registry = Registry((ROOT / '.local/clusters.json').read_text())
cfg = registry.get('lab')
assert cfg.namespaces == ('aiops-lab',) and cfg.environment == 'dev'
context = ['kubectl', '--kubeconfig', str(ROOT / '.local/kind-config'), '--context', 'kind-aiops-phase2', '-n', 'aiops-lab']
assert subprocess.run(context + ['get', 'deployment', 'web', '-o', 'name'], capture_output=True, check=True).stdout.strip() == b'deployment.apps/web'
audit = AuditService(PostgresAuditStore(URL))
approvals = ApprovalService(PostgresApprovalStore(URL), audit, PolicyClient('http://localhost:8181').evaluate)
service = ExecutionService(approvals, registry, PostgresExecutionStore(URL), audit)
op = SimpleNamespace(username='lab-operator', role='operator', sub='lab-operator')
ap = SimpleNamespace(username='lab-approver', role='approver', sub='lab-approver')
reader = KubeReader(cfg)
fixture=service.propose('lab',{'type':'rollout_restart','kind':'Deployment','namespace':'aiops-lab','name':'web'},op)
approvals.approve(fixture.id,user=ap.username,role=ap.role)
assert service.execute(fixture.id,fixture.action_hash,ap)['state']=='succeeded'
subprocess.run(context+['rollout','status','deployment/web','--timeout=120s'],check=True,capture_output=True)
before = reader.workload('aiops-lab', 'Deployment', 'web')
from app.revisions import resolve_revision
sets=[r for r in reader.replicasets('aiops-lab') if any(o.get('uid')==before['metadata']['uid'] and o.get('controller') is True for o in r['metadata'].get('ownerReferences',[]))]
import copy
def clean_template(r):
 t=copy.deepcopy(r['spec']['template']);t.get('metadata',{}).get('labels',{}).pop('pod-template-hash',None);return t
revision=min(int(r['metadata']['annotations']['deployment.kubernetes.io/revision']) for r in sets if clean_template(r)!=before['spec']['template'])
action = {'type': 'rollout_undo', 'to_revision': revision, 'kind': 'Deployment', 'namespace': 'aiops-lab', 'name': 'web'}
reference,template=resolve_revision(reader,__import__('aiops_actions').parse_action(action),before)
import time
from app.clusters import ClusterError
for attempt in range(3):
 try:
  a = service.propose('lab', action, op);break
 except ClusterError as error:
  if error.code!='server_dry_run_failed' or attempt==2:raise
  time.sleep(1)  # New read-only preview after controller resourceVersion churn; never retry execution.
preview = a.doc()['binding']['preview']
assert preview['dry_run']['exit_code'] == 0 and preview['diff']['exit_code'] in (0,1)
# Preview must leave the live spec untouched.
assert reader.workload('aiops-lab', 'Deployment', 'web')['spec'] == before['spec']
try:
    service.execute(a.id, a.action_hash, ap)
except Exception:
    pass
else:
    raise AssertionError('Unapproved undo allowed')
approvals.approve(a.id, user=ap.username, role=ap.role)
result = service.execute(a.id, a.action_hash, ap)
assert result['state'] == 'succeeded', result['state']
actual = reader.workload('aiops-lab', 'Deployment', 'web')
assert actual['spec']['template']==template
assert actual['spec']['replicas']==before['spec']['replicas']
subprocess.run(context + ['rollout', 'status', 'deployment/web', '--timeout=120s'], check=True, capture_output=True)
try:
    service.execute(a.id, a.action_hash, ap)
except Exception:
    pass
else:
    raise AssertionError('Replay allowed')
assert audit.verify().ok
print(json.dumps({'cluster': 'aiops-phase2', 'namespace': 'aiops-lab', 'dry_run': True, 'diff': True,
                  'preview_no_mutation': True, 'unapproved_denied': True, 'revision_template_exact': True,
                  'replicas_preserved': True, 'rollout': 'ready', 'replay_denied': True, 'audit': 'valid'}))
