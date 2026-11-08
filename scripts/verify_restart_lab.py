"""Restart verification for the dedicated local kind lab; never targets the VPS."""
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from app.approvals import ApprovalService, PostgresApprovalStore
from app.audit import AuditService, PostgresAuditStore
from app.clusters import Registry, KubeReader
from app.execution import ExecutionService, PostgresExecutionStore, RESTART_ANNOTATION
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
before = reader.workload('aiops-lab', 'Deployment', 'web')
action = {'type': 'rollout_restart', 'kind': 'Deployment', 'namespace': 'aiops-lab', 'name': 'web'}
a = service.propose('lab', action, op)
preview = a.doc()['binding']['preview']
assert preview['dry_run']['exit_code'] == 0 and preview['diff']['exit_code'] == 1
# Preview must leave the live spec untouched.
assert reader.workload('aiops-lab', 'Deployment', 'web')['spec'] == before['spec']
try:
    service.execute(a.id, a.action_hash, ap)
except Exception:
    pass
else:
    raise AssertionError('Unapproved restart allowed')
approvals.approve(a.id, user=ap.username, role=ap.role)
result = service.execute(a.id, a.action_hash, ap)
assert result['state'] == 'succeeded', result['state']
actual = reader.workload('aiops-lab', 'Deployment', 'web')
assert actual['spec']['template']['metadata']['annotations'][RESTART_ANNOTATION] == preview['restart_at']
assert actual['spec']['template']['spec'] == before['spec']['template']['spec']
subprocess.run(context + ['rollout', 'status', 'deployment/web', '--timeout=120s'], check=True, capture_output=True)
try:
    service.execute(a.id, a.action_hash, ap)
except Exception:
    pass
else:
    raise AssertionError('Replay allowed')
assert audit.verify().ok
print(json.dumps({'cluster': 'aiops-phase2', 'namespace': 'aiops-lab', 'dry_run': True, 'diff': True,
                  'preview_no_mutation': True, 'unapproved_denied': True, 'restart_annotation_exact': True,
                  'pod_spec_preserved': True, 'rollout': 'ready', 'replay_denied': True, 'audit': 'valid'}))
