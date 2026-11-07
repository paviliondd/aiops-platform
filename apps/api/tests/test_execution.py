import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import json

import pytest
from app.approvals import ApprovalService
from app.audit import AuditService, InMemoryAuditStore
from app.clusters import Registry, ClusterError
from app.execution import ExecutionService, MemoryExecutionStore, PostgresExecutionStore, SandboxKube
from app.policy import Decision
from .test_clusters import config
from .conftest import TEST_DB_URL

CURRENT={'kind':'Deployment','metadata':{'uid':'uid-web','resourceVersion':'10'},'spec':{'replicas':1,'template':{'spec':{'containers':[{'name':'web','resources':{'limits':{'memory':'64Mi'}}}]}}}}
ACTION={'type':'scale','kind':'Deployment','namespace':'shop','name':'web','replicas':2}
OP=SimpleNamespace(username='op',role='operator',sub='op-sub')
AP=SimpleNamespace(username='ap',role='approver',sub='ap-sub')

class FakeReader:
    current=copy.deepcopy(CURRENT)
    def __init__(self,cfg): self.cfg=cfg
    def namespace(self,ns):
        if ns not in self.cfg.namespaces: raise ClusterError('namespace_forbidden',403)
    def workload(self,*args): return copy.deepcopy(self.current)

class FakeSandbox:
    calls=[]
    def __init__(self,cfg): pass
    def preview(self,action,current): return {'diff':{'stdout':'replicas 1 -> 2'},'dry_run':{'exit_code':0}}
    def mutate(self,action,current):
        self.calls.append(action)
        return {'exit_code':0,'stdout':'scaled','stderr':'','timed_out':False}

@pytest.fixture
def execution_store(backend):
    return MemoryExecutionStore() if backend=='memory' else PostgresExecutionStore(TEST_DB_URL)

@pytest.fixture
def svc(approval_store,execution_store,tmp_path):
    FakeSandbox.calls=[];FakeReader.current=copy.deepcopy(CURRENT)
    cfg=config(tmp_path).model_copy(update={'subjects':('op-sub','ap-sub')})
    audit=AuditService(InMemoryAuditStore())
    approvals=ApprovalService(approval_store,audit,lambda inp:Decision(True,[]))
    return ExecutionService(approvals,Registry(json.dumps([cfg.model_dump(mode='json')])),execution_store,audit,FakeSandbox,FakeReader)


def approve(svc,action=ACTION):
    a=svc.propose('local',action,OP)
    svc.approvals.approve(a.id,user=AP.username,role=AP.role)
    return a


def test_bound_execution_once(svc):
    a=approve(svc)
    assert a.doc()['binding']['target']['uid']=='uid-web'
    row=svc.execute(a.id,a.action_hash,AP)
    assert row['state']=='succeeded' and row['snapshot']['replicas']==1
    with pytest.raises(Exception): svc.execute(a.id,a.action_hash,AP)
    assert len(FakeSandbox.calls)==1


def test_no_execution_before_approval(svc):
    a=svc.propose('local',ACTION,OP)
    with pytest.raises(Exception): svc.execute(a.id,a.action_hash,AP)
    assert FakeSandbox.calls==[]

@pytest.mark.parametrize('change',['hash','target','registry','gitops','namespace'])
def test_execution_rejects_changed_context(svc,change):
    a=approve(svc)
    digest=a.action_hash
    if change=='hash': digest='0'*64
    if change=='target': FakeReader.current['spec']['replicas']=10
    if change=='gitops': FakeReader.current['metadata']['labels']={'argocd.argoproj.io/instance':'web'}
    if change=='registry':
        cfg=svc.registry.get('local');svc.registry.clusters['local']=cfg.model_copy(update={'environment':'production'})
    if change=='namespace':
        cfg=svc.registry.get('local');svc.registry.clusters['local']=cfg.model_copy(update={'namespaces':('other',)})
    with pytest.raises(Exception): svc.execute(a.id,digest,AP)
    assert FakeSandbox.calls==[]


def test_opa_rechecked_after_preview(svc):
    a=approve(svc)
    svc.approvals.policy=lambda inp:Decision(False,['test-deny'])
    with pytest.raises(Exception): svc.execute(a.id,a.action_hash,AP)
    assert FakeSandbox.calls==[]


def test_crash_or_timeout_is_not_replayed(svc):
    a=approve(svc)
    class Lost(FakeSandbox):
        def mutate(self,*args):
            self.calls.append('attempt');raise OSError('lost response')
    svc.sandbox_factory=Lost
    with pytest.raises(ClusterError): svc.execute(a.id,a.action_hash,AP)
    assert svc.store.get(a.id)['state']=='unknown'
    with pytest.raises(Exception): svc.execute(a.id,a.action_hash,AP)
    assert FakeSandbox.calls==['attempt']


def test_competing_execution_claims(svc):
    a=approve(svc)
    def execute(_):
        try: return svc.execute(a.id,a.action_hash,AP)['state']=='succeeded'
        except Exception: return False
    with ThreadPoolExecutor(4) as pool: assert sum(pool.map(execute,range(4)))==1
    assert len(FakeSandbox.calls)==1


def test_sandbox_command_has_no_credentials_in_argv(tmp_path):
    cfg=config(tmp_path).model_copy(update={'sandbox_server':'https://cluster.example','write_token_file':str(tmp_path/'token')})
    (tmp_path/'ca').write_text('test-ca')
    seen=[]
    def run(spec):
        seen.append(spec)
        assert all('signature' not in arg for arg in spec.args)
        assert spec.network=='egress-proxy' and len(spec.mounts_ro)==1
        assert spec.mounts_ro[0][1]=='/input/config.json'
        return SimpleNamespace(exit_code=0,stdout='password=secret-output',stderr='',timed_out=False)
    result=SandboxKube(cfg,run).command(('version','--client'))
    assert 'secret-output' not in result['stdout']


def test_bound_approval_routes_enforce_cluster_scope_and_no_legacy_bypass(svc):
    from fastapi.testclient import TestClient
    from app import main,deps
    from app.routes_clusters import get_registry
    from app.routes_execution import get_execution_service
    from .helpers import make_token,bearer
    main.app.dependency_overrides[deps.get_approval_service]=lambda:svc.approvals
    main.app.dependency_overrides[get_registry]=lambda:svc.registry
    main.app.dependency_overrides[get_execution_service]=lambda:svc
    a=approve(svc)
    client=TestClient(main.app)
    outsider=bearer(make_token(['approver'],username='outsider'))
    assert client.get('/api/approvals',headers=outsider).json()['items']==[]
    assert client.get('/api/approvals/'+a.id,headers=outsider).status_code==403
    assert client.post('/api/approvals/'+a.id+'/approve',headers=outsider,json={}).status_code==403
    allowed=bearer(make_token(['approver'],username='ap',sub='ap-sub'))
    assert client.get('/api/approvals/'+a.id,headers=allowed).json()['binding']['cluster_id']=='local'
    response=client.post('/api/approvals/'+a.id+'/execute',headers=allowed,json={'expected_hash':a.action_hash})
    assert response.status_code==409 and response.json()['detail']['code']=='use_bound_execution'
    assert FakeSandbox.calls==[]


def test_patch_preview_does_not_silently_ignore_unknown_container(tmp_path):
    cfg=config(tmp_path)
    action={'type':'patch_resource','kind':'Deployment','namespace':'shop','name':'web','patch':{'spec':{'template':{'spec':{'containers':[{'name':'missing','resources':{'limits':{'memory':'128Mi'}}}]}}}}}
    with pytest.raises(ClusterError) as error:SandboxKube(cfg).preview(action,copy.deepcopy(CURRENT))
    assert error.value.code=='container_not_found'
