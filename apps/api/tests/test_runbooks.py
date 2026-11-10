import copy
import os
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import pytest
from app.runbooks import RunbookService,MemoryRunbooks,PostgresRunbooks,signature
from aiops_actions import content_hash
from app.clusters import ClusterError
from app import db
from .test_execution import svc,execution_store,ACTION,OP,AP,FakeSandbox,FakeReader
from .test_clusters import incident_store
from .conftest import TEST_DB_URL

ADMIN=SimpleNamespace(username='owner',role='admin',sub='op-sub')
ROW={'id':'incident','fingerprint':'runbook-test','cluster_id':'local','namespace':'shop','signals':['OOMKilled'],'evidence':{
    'owner':{'status':'available','workload':{'kind':'Deployment','name':'web','uid':'uid-web'}},
    'pod':{'spec':{'containers':[{'name':'web','image':'nginx:1.27'}]},'status':{'containerStatuses':[{'name':'web','imageID':'docker-pullable://nginx@sha256:'+'a'*64}]}},'logs':{'web':'allocation failed error 137'}}}

@pytest.fixture
def runbooks(svc,incident_store,backend):
    if backend=='postgres':
        with db.connect(TEST_DB_URL) as c:
            if not c.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone():pytest.skip('pgvector extension required')
    incident_store.upsert(copy.deepcopy(ROW))
    a=svc.propose('local',ACTION,OP,incident_id='incident');svc.approvals.approve(a.id,user=AP.username,role=AP.role)
    row=svc.execute(a.id,a.action_hash,AP);row['recovery']={'verdict':'healthy','metrics':{'status':'available'}};svc.store.save(a.id,row)
    store=MemoryRunbooks() if backend=='memory' else PostgresRunbooks(TEST_DB_URL)
    return RunbookService(svc,incident_store,store),a.id


def save(runbooks):
    service,source=runbooks;a=service.propose(source,ADMIN)
    service.execution.approvals.approve(a.id,user=AP.username,role=AP.role)
    return service.execute(a.id,a.action_hash,ADMIN),a


def test_successful_approved_runbook_is_only_a_suggestion(runbooks):
    service,source=runbooks;row,a=save(runbooks)
    found=service.suggestions(ROW,OP)
    assert len(found)==1 and found[0]['requires_new_proposal_and_approval'] is True
    assert found[0]['success_count']==1 and found[0]['failure_count']==0
    assert 'logs' not in row and 'evidence' not in row
    assert len(FakeSandbox.calls)==1  # Saving/searching never executes a Kubernetes action.
    with pytest.raises(Exception):service.execute(a.id,a.action_hash,ADMIN)
    with pytest.raises(ClusterError):service.execution.execute(a.id,a.action_hash,AP)

@pytest.mark.parametrize('field',['image','namespace','workload','signal','log_error'])
def test_similar_but_different_context_never_reuses_runbook(runbooks,field):
    service,source=runbooks;save(runbooks);row=copy.deepcopy(ROW)
    if field=='image':row['evidence']['pod']['spec']['containers'][0]['image']='nginx:2'
    if field=='namespace':row['namespace']='other'
    if field=='workload':row['evidence']['owner']['workload']['name']='another'
    if field=='signal':row['signals']=['CrashLoopBackOff']
    if field=='log_error':row['evidence']['logs']['web']='allocation failed error 139'
    if field=='namespace':
        with pytest.raises(ClusterError):service.suggestions(row,OP)
    else:assert service.suggestions(row,OP)==[]

@pytest.mark.parametrize('state',['not_approved','degraded','unknown','rolled_back','failed','not_admin'])
def test_rejected_unhealthy_or_unauthorized_source_cannot_be_stored(runbooks,state):
    service,source=runbooks;actor=ADMIN;result=service.execution.store.get(source)
    if state=='not_approved':
        a=service.execution.approvals.get(source);a.status='rejected'
        with service.execution.approvals.store.transaction() as tx:tx.save(a)
    if state in ('degraded','unknown'):result['recovery']['verdict']=state
    if state=='rolled_back':result['rollback']={'state':'succeeded'}
    if state=='failed':result['state']='failed'
    if state=='not_admin':actor=OP
    service.execution.store.save(source,result)
    with pytest.raises(ClusterError):service.propose(source,actor)


def test_save_needs_distinct_approver_and_bound_hash(runbooks):
    service,source=runbooks;a=service.propose(source,ADMIN)
    with pytest.raises(Exception):service.execution.approvals.approve(a.id,user=ADMIN.username,role='admin')
    with pytest.raises(Exception):service.execute(a.id,a.action_hash,ADMIN)
    service.execution.approvals.approve(a.id,user=AP.username,role=AP.role)
    with pytest.raises(Exception):service.execute(a.id,'0'*64,ADMIN)
    result=service.execution.store.get(source);result['rollback']={'state':'succeeded'};service.execution.store.save(source,result)
    with pytest.raises(ClusterError):service.execute(a.id,a.action_hash,ADMIN)


def test_admin_can_disable_even_after_source_rollback_then_delete(runbooks):
    service,source=runbooks;row,a=save(runbooks)
    result=service.execution.store.get(source);result['rollback']={'state':'succeeded'};service.execution.store.save(source,result)
    assert service.suggestions(ROW,OP)==[]
    for operation in ('disable','delete'):
        a=service.propose(source,ADMIN,operation,source)
        service.execution.approvals.approve(a.id,user=AP.username,role=AP.role)
        row=service.execute(a.id,a.action_hash,ADMIN)
        assert row['enabled'] is False
    assert row['deleted'] and row['actions']==[]


def test_expired_runbook_is_not_suggested_and_renewal_is_approved(runbooks):
    service,source=runbooks;row,a=save(runbooks)
    changed=copy.deepcopy(row);changed['expires_at']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat();changed['revision']+=1
    context,vector=signature(ROW);assert service.store.apply(source,row['revision'],changed,vector)
    assert service.suggestions(ROW,OP)==[]
    a=service.propose(source,ADMIN,'renew',source,7);service.execution.approvals.approve(a.id,user=AP.username,role=AP.role)
    service.execute(a.id,a.action_hash,ADMIN)
    assert len(service.suggestions(ROW,OP))==1


def test_runbook_api_requires_admin_and_disabled_is_explicit():
    from fastapi.testclient import TestClient
    from app.main import app
    from .helpers import bearer,make_token
    client=TestClient(app)
    body={'source_execution':'source'}
    assert client.post('/api/runbooks/proposals',json=body).status_code==401
    assert client.post('/api/runbooks/proposals',json=body,headers=bearer(make_token(['operator']))).status_code==403
    assert client.post('/api/runbooks/proposals',json=body,headers=bearer(make_token(['admin']))).status_code==503


def test_reuse_has_fresh_preview_approval_and_feedback_comes_from_execution(runbooks):
    service,source=runbooks;row,a=save(runbooks)
    reuse=service.reuse(row['id'],ROW,OP)
    assert reuse.status=='pending' and reuse.id!=source
    assert reuse.doc()['binding']['runbook_origin']=={'id':row['id'],'revision':1,'context_hash':content_hash(row['context'])}
    with pytest.raises(Exception):service.execution.execute(reuse.id,reuse.action_hash,AP)
    service.execution.approvals.approve(reuse.id,user=AP.username,role=AP.role)
    outcome=service.execution.execute(reuse.id,reuse.action_hash,AP)
    assert service.suggestions(ROW,OP)[0]['unknown_count']==1
    outcome['recovery']={'verdict':'healthy'};service.execution.store.save(reuse.id,outcome)
    assert service.suggestions(ROW,OP)[0]['success_count']==2
    outcome['rollback']={'state':'succeeded'};service.execution.store.save(reuse.id,outcome)
    found=service.suggestions(ROW,OP)[0]
    assert found['success_count']==1 and found['failure_count']==1 and found['unknown_count']==0
    assert service.suggestions(ROW,OP)[0]['failure_count']==1  # Reads never increment counters.


def test_admin_can_replace_action_only_with_new_verified_success_same_context(runbooks):
    service,source=runbooks;row,a=save(runbooks)
    action={**ACTION,'replicas':3}
    verified=service.execution.propose('local',action,OP,incident_id='incident');service.execution.approvals.approve(verified.id,user=AP.username,role=AP.role)
    result=service.execution.execute(verified.id,verified.action_hash,AP);result['recovery']={'verdict':'healthy'};service.execution.store.save(verified.id,result)
    replacement=service.propose(verified.id,ADMIN,'replace',row['id'])
    service.execution.approvals.approve(replacement.id,user=AP.username,role=AP.role)
    replaced=service.execute(replacement.id,replacement.action_hash,ADMIN)
    assert replaced['actions'][0]['replicas']==3 and replaced['revision']==2
    assert service.get(row['id'],ADMIN)['source_execution']==verified.id


def test_mutable_image_tag_without_digest_is_not_reused(runbooks):
    service,source=runbooks;save(runbooks);row=copy.deepcopy(ROW)
    row['evidence']['pod']['status']={}
    with pytest.raises(ClusterError) as error:service.suggestions(row,OP)
    assert error.value.code=='runbook_image_digest_required'
    row=copy.deepcopy(ROW);row['evidence']['pod']['status']['containerStatuses'][0]['imageID']='docker-pullable://nginx@sha256:'+'b'*64
    assert service.suggestions(row,OP)==[]


def test_recreated_workload_and_disabled_runbook_cannot_create_reuse_proposal(runbooks):
    service,source=runbooks;row,a=save(runbooks)
    changed=copy.deepcopy(ROW);changed['evidence']['owner']['workload']['uid']='different-workload'
    with pytest.raises(ClusterError):service.reuse(row['id'],changed,OP)
    disabled=service.propose(source,ADMIN,'disable',row['id']);service.execution.approvals.approve(disabled.id,user=AP.username,role=AP.role);service.execute(disabled.id,disabled.action_hash,ADMIN)
    with pytest.raises(ClusterError):service.reuse(row['id'],ROW,OP)


def test_management_compare_and_swap_rejects_stale_approved_update(runbooks):
    service,source=runbooks;row,a=save(runbooks)
    first=service.propose(source,ADMIN,'renew',row['id'],7);second=service.propose(source,ADMIN,'renew',row['id'],14)
    for proposal in (first,second):service.execution.approvals.approve(proposal.id,user=AP.username,role=AP.role)
    service.execute(first.id,first.action_hash,ADMIN)
    with pytest.raises(ClusterError):service.execute(second.id,second.action_hash,ADMIN)
    assert service.get(row['id'],ADMIN)['revision']==2


def test_runbook_reuse_checks_live_workload_uid(runbooks):
    service, _ = runbooks
    row, _ = save(runbooks)
    FakeReader.current["metadata"]["uid"] = "recreated-after-incident"
    with pytest.raises(ClusterError, match="incident_workload_changed"):
        service.reuse(row["id"], ROW, OP)


def test_legacy_hotfix_bound_to_recreated_workload_cannot_train_runbooks(runbooks):
    service, _ = runbooks
    execution = service.execution
    FakeReader.current["metadata"]["uid"] = "recreated-after-incident"
    # Historical callers could bind an incident without checking its controller UID.
    legacy = execution.propose("local", ACTION, OP, incident_id=ROW["id"])
    execution.approvals.approve(legacy.id, user=AP.username, role=AP.role)
    result = execution.execute(legacy.id, legacy.action_hash, AP)
    result["recovery"] = {"verdict": "healthy"}
    execution.store.save(legacy.id, result)
    with pytest.raises(ClusterError, match="runbook_source_workload_changed"):
        service.propose(legacy.id, ADMIN)
