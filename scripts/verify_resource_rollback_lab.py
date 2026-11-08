"""Approved resource inverse through real sandbox; dedicated local kind lab only."""
import copy
import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from verify_chaos_lab import validate_scope
from app.clusters import Registry,KubeReader
from app.approvals import ApprovalService,PostgresApprovalStore
from app.execution import ExecutionService,PostgresExecutionStore
from app.audit import AuditService,PostgresAuditStore
from app.policy import PolicyClient
from app.watchdog import approved_rollback


def main():
    root=Path(__file__).resolve().parents[1]
    k=['kubectl','--kubeconfig',str(root/'.local/kind-config'),'--context','kind-aiops-phase2','-n','aiops-lab']
    server=json.loads(subprocess.check_output(k+['config','view','--minify','-o','json']))['clusters'][0]['cluster']['server']
    registry=Registry((root/'.local/clusters.json').read_text());cfg=registry.get('lab')
    validate_scope(server,cfg)
    reader=KubeReader(cfg);url='postgresql://aiops:aiops_dev_only@localhost:5432/aiops'
    audit=AuditService(PostgresAuditStore(url));approvals=ApprovalService(PostgresApprovalStore(url),audit,PolicyClient('http://localhost:8181').evaluate)
    service=ExecutionService(approvals,registry,PostgresExecutionStore(url),audit)
    op=SimpleNamespace(username='lab-operator',role='operator',sub='lab-operator');ap=SimpleNamespace(username='lab-approver',role='approver',sub='lab-approver')
    def current():return reader.workload('aiops-lab','Deployment','web')
    baseline=copy.deepcopy(current()['spec']['template'])
    container=baseline['spec']['containers'][0]['name']
    def stable():
        subprocess.run(k+['rollout','status','deployment/web','--timeout=120s'],capture_output=True,check=True)
        previous=None;unchanged=0
        for _ in range(30):
            version=current()['metadata']['resourceVersion'];unchanged=unchanged+1 if version==previous else 0;previous=version
            if unchanged>=2:return
            time.sleep(.5)
        raise RuntimeError('Lab target did not settle')
    def patch(request,limit):return {'type':'patch_resource','kind':'Deployment','namespace':'aiops-lab','name':'web','patch':{'spec':{'template':{'spec':{'containers':[{'name':container,'resources':{'requests':{'memory':request},'limits':{'memory':limit}}}]}}}}}
    def propose(action):
        a=service.propose('lab',action,op);approvals.approve(a.id,user=ap.username,role=ap.role);return a
    def execute(action):
        a=propose(action);result=service.execute(a.id,a.action_hash,ap);assert result['state']=='succeeded';stable();return a
    stable();execute(patch('32Mi','128Mi'))
    forward=execute(patch('64Mi','256Mi'))
    inverse=propose(patch('32Mi','128Mi'))
    assert approved_rollback(service,forward.id,inverse.id,ap)['state']=='succeeded';stable()
    resources=current()['spec']['template']['spec']['containers'][0]['resources']
    assert resources['requests']['memory']=='32Mi' and resources['limits']['memory']=='128Mi'
    try:approved_rollback(service,forward.id,inverse.id,ap)
    except Exception:pass
    else:raise AssertionError('Rollback replay allowed')
    # Restore the baseline template through another exact, approved revision undo.
    if current()['spec']['template']!=baseline:
        matches=[]
        for rs in reader.replicasets('aiops-lab'):
            if not any(o.get('uid')==current()['metadata']['uid'] and o.get('controller') is True for o in rs['metadata'].get('ownerReferences',[])):continue
            template=copy.deepcopy(rs['spec']['template']);template.get('metadata',{}).get('labels',{}).pop('pod-template-hash',None)
            if template==baseline:matches.append(int(rs['metadata']['annotations']['deployment.kubernetes.io/revision']))
        assert len(matches)==1
        execute({'type':'rollout_undo','kind':'Deployment','namespace':'aiops-lab','name':'web','to_revision':matches[0]})
    assert current()['spec']['template']==baseline and audit.verify().ok
    print(json.dumps({'cluster':'aiops-phase2','namespace':'aiops-lab','forward_resource_patch':'succeeded','approved_inverse':'succeeded','old_values_exact':True,'replay_denied':True,'baseline_template_restored':True,'rollout_ready':True,'audit_valid':True,'scope':'direct approved rollback integration; not automatic Temporal/Prometheus acceptance'}))

if __name__=='__main__':main()
