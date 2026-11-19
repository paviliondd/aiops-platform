import copy
import json
import pytest
from app.clusters import ClusterError
from .test_execution import svc, execution_store, CURRENT, FakeReader, OP, AP
from .test_restart_execution import RecordingSandbox

UNDO = {'type': 'rollout_undo', 'kind': 'Deployment', 'namespace': 'shop', 'name': 'web', 'to_revision': 1}
RS = {'metadata': {'uid': 'rs-1', 'name': 'web-old', 'namespace': 'shop',
      'ownerReferences': [{'uid': 'uid-web', 'kind': 'Deployment', 'controller': True}],
      'annotations': {'deployment.kubernetes.io/revision': '1'}},
      'spec': {'template': {'metadata': {'labels': {'app': 'web', 'pod-template-hash': 'old'}},
               'spec': {'containers': [{'name': 'web', 'image': 'old:1', 'env': [{'name': 'PASSWORD', 'value': 'secret-value'}]}]}}}}

@pytest.fixture
def undo_svc(svc, monkeypatch):
    rows = [copy.deepcopy(RS)]
    monkeypatch.setattr(FakeReader, 'replicasets', lambda self, ns: copy.deepcopy(rows), raising=False)
    sandbox = RecordingSandbox(svc.registry.get('local'))
    svc.sandbox_factory = lambda cfg: sandbox
    return svc, rows, sandbox


def test_explicit_revision_bound_and_template_not_stored(undo_svc):
    service, rows, sandbox = undo_svc
    a = service.propose('local', UNDO, OP)
    assert 'secret-value' not in a.payload
    assert a.doc()['binding']['revision']['uid'] == 'rs-1'
    service.approvals.approve(a.id, user=AP.username, role=AP.role)
    assert service.execute(a.id, a.action_hash, AP)['state'] == 'succeeded'
    args,patch = sandbox.commands[-1]
    assert 'secret-value' not in str(args) and '--patch-file=/input/proposed.json' in args
    assert [x['op'] for x in patch] == ['test', 'test', 'replace']
    assert patch[0]['value'] == 'uid-web' and patch[1]['value'] == '10'
    assert 'pod-template-hash' not in patch[2]['value']['metadata']['labels']
    assert patch[2]['path'] == '/spec/template'
    with pytest.raises(Exception): service.execute(a.id, a.action_hash, AP)
    assert len(sandbox.commands) == 3

@pytest.mark.parametrize('change', ['missing', 'duplicate', 'other_owner', 'non_controller', 'namespace'])
def test_wrong_revision_rejected_before_sandbox(undo_svc, change):
    service, rows, sandbox = undo_svc
    if change == 'missing': rows.clear()
    if change == 'duplicate': rows.append(copy.deepcopy(rows[0]))
    if change == 'other_owner': rows[0]['metadata']['ownerReferences'][0]['uid'] = 'other'
    if change == 'non_controller': rows[0]['metadata']['ownerReferences'][0]['controller'] = False
    if change == 'namespace': rows[0]['metadata']['namespace'] = 'outside'
    with pytest.raises(ClusterError): service.propose('local', UNDO, OP)
    assert sandbox.commands == []

@pytest.mark.parametrize('change', ['uid', 'template', 'missing'])
def test_revision_changed_after_preview_never_executes(undo_svc, change):
    service, rows, sandbox = undo_svc
    a = service.propose('local', UNDO, OP)
    service.approvals.approve(a.id, user=AP.username, role=AP.role)
    if change == 'uid': rows[0]['metadata']['uid'] = 'replacement'
    if change == 'template': rows[0]['spec']['template']['spec']['containers'][0]['image'] = 'other:2'
    if change == 'missing': rows.clear()
    with pytest.raises(ClusterError): service.execute(a.id, a.action_hash, AP)
    assert len(sandbox.commands) == 2

@pytest.mark.parametrize('action', [{k:v for k,v in UNDO.items() if k!='to_revision'}, {**UNDO, 'kind':'StatefulSet'}])
def test_implicit_undo_and_unsupported_kind_rejected(undo_svc, action):
    service, rows, sandbox = undo_svc
    with pytest.raises(ClusterError): service.propose('local', action, OP)
    assert sandbox.commands == []


def test_raw_revision_diagnostics_never_persist(undo_svc):
    service, rows, sandbox = undo_svc
    original = sandbox.command
    def noisy(args, manifest=None):
        result = original(args,manifest)
        return {**result,'stdout':'secret-value','stderr':'secret-value'}
    sandbox.command = noisy
    a = service.propose('local', UNDO, OP)
    assert 'secret-value' not in a.payload
    service.approvals.approve(a.id,user=AP.username,role=AP.role)
    result = service.execute(a.id,a.action_hash,AP)
    assert 'secret-value' not in json.dumps(result)
