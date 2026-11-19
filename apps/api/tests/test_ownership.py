import copy
from types import SimpleNamespace
import pytest
from app.ownership import pod_owner
from app.clusters import ClusterError
from app.incidents import IncidentService
from app.audit import AuditService,InMemoryAuditStore
from .test_clusters import incident_store
from .test_incident_history import document

POD={'metadata':{'namespace':'shop','ownerReferences':[{'apiVersion':'apps/v1','kind':'ReplicaSet','name':'web-rs','uid':'rs-id','controller':True}]}}
RS={'metadata':{'namespace':'shop','name':'web-rs','uid':'rs-id','ownerReferences':[{'apiVersion':'apps/v1','kind':'Deployment','name':'web','uid':'deploy-id','controller':True}]}}
WORKLOAD={'metadata':{'namespace':'shop','name':'web','uid':'deploy-id','annotations':{'argocd.argoproj.io/tracking-id':'application'}}}

class Reader:
    def namespace(self,ns):assert ns=='shop'
    def replicasets(self,ns):return [copy.deepcopy(RS)]
    def workload(self,*args):return copy.deepcopy(WORKLOAD)


def test_controller_uid_chain_carries_gitops_marker():
    owner=pod_owner(Reader(),POD)
    assert owner['status']=='available' and owner['workload']=={'kind':'Deployment','name':'web','uid':'deploy-id'}
    assert owner['gitops']==['ArgoCD'] and 'annotations' not in str(owner)

@pytest.mark.parametrize('change',['uid','namespace','not_controller','forbidden_kind'])
def test_owner_resolution_does_not_guess_or_read_forbidden_kind(change):
    pod=copy.deepcopy(POD)
    if change=='uid':pod['metadata']['ownerReferences'][0]['uid']='wrong'
    if change=='not_controller':pod['metadata']['ownerReferences'][0]['controller']=False
    if change=='forbidden_kind':pod['metadata']['ownerReferences'][0]['kind']='Secret'
    r=Reader()
    if change=='namespace':r.workload=lambda *args:{'metadata':{'namespace':'other','name':'web','uid':'deploy-id'}}
    assert pod_owner(r,pod)['status']!='available'


@pytest.mark.parametrize('wrong', [{'apiVersion': 'example.com/v1'}, {'uid': ''}, {'name': ''}])
def test_invalid_controller_reference_is_rejected_before_reads(wrong):
    pod = copy.deepcopy(POD)
    pod['metadata']['ownerReferences'][0].update(wrong)
    reader = Reader()
    reader.replicasets = lambda ns: pytest.fail('invalid owner reference caused a Kubernetes read')
    assert pod_owner(reader, pod) == {'status': 'unavailable', 'reason': 'invalid_controller_reference', 'gitops': []}


def test_rca_cannot_target_another_workload_in_same_namespace(incident_store):
    import json
    row=document('incident');row['evidence']['owner']={'status':'available','workload':{'kind':'Deployment','name':'web','uid':'deploy-id'}}
    incident_store.upsert(row)
    action={'type':'scale','kind':'Deployment','namespace':'shop','name':'another','replicas':2}
    gateway=SimpleNamespace(complete=lambda **kwargs:{'model':'configured','text':json.dumps({'root_cause':'test','explanation':'test','confidence':.1,'actions':[action]})})
    with pytest.raises(ClusterError):IncidentService(incident_store,AuditService(InMemoryAuditStore())).analyze('incident',gateway,'operator')
    assert incident_store.get('incident')['analysis_status']=='failed'


def test_rca_accepts_resolved_workload_in_incident_namespace(incident_store):
    import json
    row=document('incident');row['evidence']['owner']={'status':'available','workload':{'kind':'Deployment','name':'web','uid':'deploy-id'}}
    incident_store.upsert(row)
    action={'type':'scale','kind':'Deployment','namespace':'shop','name':'web','replicas':2}
    gateway=SimpleNamespace(complete=lambda **kwargs:{'model':'configured','text':json.dumps({'root_cause':'test','explanation':'test','confidence':.1,'actions':[action]})})
    IncidentService(incident_store,AuditService(InMemoryAuditStore())).analyze('incident',gateway,'operator')
    assert incident_store.get('incident')['analysis_status']=='complete'
