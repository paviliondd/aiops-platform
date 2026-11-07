"""Real Kubernetes + OPA + Postgres + Docker sandbox integration; lab only."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from app.clusters import Registry,KubeReader,ClusterError
from app.approvals import ApprovalService
from app.audit import AuditService,PostgresAuditStore
from app.incidents import IncidentService,PostgresIncidentStore
from app.execution import ExecutionService,PostgresExecutionStore
from app.policy import PolicyClient

URL='postgresql://aiops:aiops_dev_only@localhost:5432/aiops'
registry=Registry(Path('.local/clusters.json').read_text())
audit=AuditService(PostgresAuditStore(URL))
approvals=ApprovalService(__import__('app.approvals',fromlist=['PostgresApprovalStore']).PostgresApprovalStore(URL),audit,PolicyClient('http://localhost:8181').evaluate)
svc=ExecutionService(approvals,registry,PostgresExecutionStore(URL),audit)
op=SimpleNamespace(username='lab-operator',role='operator',sub='lab-operator')
ap=SimpleNamespace(username='lab-approver',role='approver',sub='lab-approver')
action={'type':'scale','kind':'Deployment','namespace':'aiops-lab','name':'web','replicas':2}
reader=KubeReader(registry.get('lab'))
results={'cluster':'aiops-phase2','namespace':'aiops-lab'}
results['pods']=len(reader.pods('aiops-lab'))
inc=IncidentService(PostgresIncidentStore(URL),audit)
rows=inc.collect(reader,'aiops-lab','lab-test')
results['incidents']=len(rows);results['signals']=[r['signals'] for r in rows]
if rows:
    first=rows[0]
    again=inc.collect(reader,'aiops-lab','lab-test')
    assert any(r['id']==first['id'] for r in again)
    results['dedup']=True
try:
    reader.logs('kube-system','any','any')
    raise AssertionError('Forbidden namespace allowed')
except ClusterError: results['namespace_denied']=True
proposal=svc.propose('lab',action,op)
results['server_dry_run']=proposal.doc()['binding']['preview']['dry_run']['exit_code']==0
results['diff_returned']=proposal.doc()['binding']['preview']['diff']['exit_code'] in (0,1)
try:
    svc.execute(proposal.id,proposal.action_hash,ap)
    raise AssertionError('Unapproved execution allowed')
except Exception as e:
    if isinstance(e,AssertionError): raise
    results['unapproved_denied']=True
approvals.approve(proposal.id,user=ap.username,role=ap.role)
execution=svc.execute(proposal.id,proposal.action_hash,ap)
results['execution_state']=execution['state']
if execution['state']!='succeeded':
    # Error output is already scrubbed, but avoid printing environment details.
    raise RuntimeError('Lab execution did not succeed: '+execution['state'])
actual=reader.workload('aiops-lab','Deployment','web')
assert actual['spec']['replicas']==2
results['replicas_verified']=2
try:
    svc.execute(proposal.id,proposal.action_hash,ap)
    raise AssertionError('Replay allowed')
except Exception as e:
    if isinstance(e,AssertionError): raise
    results['replay_denied']=True
results['audit_verified']=audit.verify()
print(json.dumps(results,indent=2,default=str))
