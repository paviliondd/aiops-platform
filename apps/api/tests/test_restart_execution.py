"""Restart previews bind the exact annotation patch to an ordinary one-use approval."""
import copy
import json

import pytest
from aiops_actions import content_hash
from app.clusters import ClusterError
from app.execution import SandboxKube
from .test_clusters import config
from .test_execution import CURRENT, OP, AP, FakeReader, svc, execution_store

RESTART = {'type': 'rollout_restart', 'kind': 'Deployment', 'namespace': 'shop', 'name': 'web'}
MARKER = 'kubectl.kubernetes.io/restartedAt'


class RecordingSandbox(SandboxKube):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.commands = []
        self.exit_code = 0

    def command(self, args, manifest=None):
        self.commands.append((args, copy.deepcopy(manifest)))
        return {'exit_code': self.exit_code, 'stdout': '', 'stderr': '', 'timed_out': False}


@pytest.mark.parametrize('kind', ['StatefulSet', 'DaemonSet'])
def test_restart_unsupported_controllers_fail_before_sandbox(tmp_path, kind):
    sandbox = RecordingSandbox(config(tmp_path))
    with pytest.raises(ClusterError):
        sandbox.preview({**RESTART, 'kind': kind}, {**copy.deepcopy(CURRENT), 'spec': {**copy.deepcopy(CURRENT['spec']), 'updateStrategy': {'type':'OnDelete'}}})
    assert sandbox.commands == []


@pytest.mark.parametrize('preview', [None, {}, {'restart_at': 'arbitrary'},
    {'restart_at': '2026-11-08T00:00:00.000000Z', 'proposed_spec_hash': '0' * 64}])
def test_restart_cannot_mutate_without_matching_preview(tmp_path, preview):
    sandbox = RecordingSandbox(config(tmp_path))
    with pytest.raises(ClusterError):
        sandbox.mutate(RESTART, copy.deepcopy(CURRENT), preview=preview)
    assert sandbox.commands == []


def test_restart_exact_preview_reused_and_input_unchanged(tmp_path):
    sandbox = RecordingSandbox(config(tmp_path))
    current = copy.deepcopy(CURRENT)
    preview = sandbox.preview(RESTART, current)
    assert current == CURRENT
    proposed = sandbox.commands[1][1]
    assert proposed['spec']['template']['metadata']['annotations'][MARKER] == preview['restart_at']
    assert preview['proposed_spec_hash'] == content_hash(proposed['spec'])
    sandbox.mutate(RESTART, current, preview=preview)
    args, manifest = sandbox.commands[-1]
    assert manifest is None and 'rollout' not in args
    patch = json.loads(args[-1])
    assert '--type=merge' in args
    assert patch == {'metadata': {'uid': 'uid-web', 'resourceVersion': '10'},
                     'spec': {'template': {'metadata': {'annotations': {MARKER: preview['restart_at']}}}}}


def test_restart_server_dry_run_failure_does_not_diff_or_write(tmp_path):
    sandbox = RecordingSandbox(config(tmp_path)); sandbox.exit_code = 2
    with pytest.raises(ClusterError): sandbox.preview(RESTART, copy.deepcopy(CURRENT))
    assert len(sandbox.commands) == 1
    assert '--dry-run=server' in sandbox.commands[0][0]


def test_restart_service_bound_once(svc):
    sandbox = RecordingSandbox(svc.registry.get('local'))
    svc.sandbox_factory = lambda cfg: sandbox
    a = svc.propose('local', RESTART, OP)
    assert len(sandbox.commands) == 2
    with pytest.raises(Exception): svc.execute(a.id, a.action_hash, AP)
    assert len(sandbox.commands) == 2
    svc.approvals.approve(a.id, user=AP.username, role=AP.role)
    row = svc.execute(a.id, a.action_hash, AP)
    assert row['state'] == 'succeeded'
    assert json.loads(sandbox.commands[-1][0][-1])['spec']['template']['metadata']['annotations'][MARKER] == a.doc()['binding']['preview']['restart_at']
    with pytest.raises(Exception): svc.execute(a.id, a.action_hash, AP)
    assert len(sandbox.commands) == 3


@pytest.mark.parametrize('change', ['spec', 'uid', 'gitops', 'hash', 'policy'])
def test_restart_service_rejects_changed_context(svc, change):
    from app.policy import Decision
    sandbox = RecordingSandbox(svc.registry.get('local')); svc.sandbox_factory = lambda cfg: sandbox
    a = svc.propose('local', RESTART, OP)
    svc.approvals.approve(a.id, user=AP.username, role=AP.role)
    digest = a.action_hash
    if change == 'spec': FakeReader.current['spec']['replicas'] = 3
    if change == 'uid': FakeReader.current['metadata']['uid'] = 'replacement'
    if change == 'gitops': FakeReader.current['metadata']['labels'] = {'argocd.argoproj.io/instance': 'web'}
    if change == 'hash': digest = '0' * 64
    if change == 'policy': svc.approvals.policy = lambda inp: Decision(False, ['denied'])
    with pytest.raises(Exception): svc.execute(a.id, digest, AP)
    assert len(sandbox.commands) == 2


@pytest.mark.parametrize('field,value', [('paused', True), ('replicas', 0)])
def test_restart_inactive_deployment_rejected(tmp_path, field, value):
    sandbox = RecordingSandbox(config(tmp_path)); current = copy.deepcopy(CURRENT)
    current['spec'][field] = value
    with pytest.raises(ClusterError): sandbox.preview(RESTART, current)
    assert sandbox.commands == []


def test_restart_preserves_template_and_annotations(tmp_path):
    sandbox = RecordingSandbox(config(tmp_path)); current = copy.deepcopy(CURRENT)
    current['spec']['template']['metadata'] = {'labels': {'app': 'web'}, 'annotations': {'existing': 'keep'}}
    sandbox.preview(RESTART, current)
    template = sandbox.commands[1][1]['spec']['template']
    assert template['metadata']['annotations']['existing'] == 'keep'
    assert template['metadata']['labels'] == {'app': 'web'}
    assert template['spec'] == current['spec']['template']['spec']


def test_restart_production_needs_two_distinct_approvers(svc):
    cfg = svc.registry.get('local')
    svc.registry.clusters['local'] = cfg.model_copy(update={'environment': 'production'})
    sandbox = RecordingSandbox(cfg); svc.sandbox_factory = lambda cfg: sandbox
    a = svc.propose('local', RESTART, OP)
    with pytest.raises(Exception): svc.approvals.approve(a.id, user=OP.username, role='admin')
    svc.approvals.approve(a.id, user=AP.username, role=AP.role)
    with pytest.raises(Exception): svc.execute(a.id, a.action_hash, AP)
    assert len(sandbox.commands) == 2
    svc.approvals.approve(a.id, user='second', role='admin')
    assert svc.execute(a.id, a.action_hash, AP)['state'] == 'succeeded'


def test_restart_timeout_not_replayed(svc):
    sandbox = RecordingSandbox(svc.registry.get('local')); svc.sandbox_factory = lambda cfg: sandbox
    a = svc.propose('local', RESTART, OP)
    svc.approvals.approve(a.id, user=AP.username, role=AP.role)
    def timed_out(args, manifest=None):
        sandbox.commands.append((args, None))
        return {'exit_code': 124, 'stdout': '', 'stderr': '', 'timed_out': True}
    sandbox.command = timed_out
    assert svc.execute(a.id, a.action_hash, AP)['state'] == 'unknown'
    with pytest.raises(Exception): svc.execute(a.id, a.action_hash, AP)
    assert len(sandbox.commands) == 3


@pytest.mark.parametrize('kind', ['StatefulSet','DaemonSet'])
def test_restart_rolling_controllers_supported(tmp_path,kind):
    sandbox=RecordingSandbox(config(tmp_path));current=copy.deepcopy(CURRENT)
    current['status']={'desiredNumberScheduled':1}
    action={**RESTART,'kind':kind}
    preview=sandbox.preview(action,current)
    sandbox.mutate(action,current,preview=preview)
    assert f"{kind.lower()}/web" in sandbox.commands[-1][0]


def test_restart_statefulset_partition_rejected(tmp_path):
    sandbox=RecordingSandbox(config(tmp_path));current=copy.deepcopy(CURRENT)
    current['spec']['updateStrategy']={'type':'RollingUpdate','rollingUpdate':{'partition':1}}
    with pytest.raises(ClusterError):sandbox.preview({**RESTART,'kind':'StatefulSet'},current)
    assert sandbox.commands==[]


@pytest.mark.parametrize('action', [RESTART, {'type':'scale','kind':'Deployment','namespace':'shop','name':'web','replicas':2},
    {'type':'patch_resource','kind':'Deployment','namespace':'shop','name':'web','patch':{'spec':{'template':{'spec':{'containers':[{'name':'web','resources':{'limits':{'memory':'128Mi'}}}]}}}}}])
def test_raw_server_diff_never_stored_for_any_preview(tmp_path,action):
    sandbox=RecordingSandbox(config(tmp_path))
    original=sandbox.command
    def noisy(args,manifest=None):
        result=original(args,manifest)
        return {**result,'stdout':'UNRECOGNIZABLE_LITERAL_SECRET','stderr':'UNRECOGNIZABLE_LITERAL_SECRET'}
    sandbox.command=noisy
    preview=sandbox.preview(action,copy.deepcopy(CURRENT))
    assert 'UNRECOGNIZABLE_LITERAL_SECRET' not in json.dumps(preview)
    assert len(sandbox.commands)==2


def test_preview_timeout_never_yields_approval_data(tmp_path):
    sandbox=RecordingSandbox(config(tmp_path))
    original=sandbox.command
    def timeout(args,manifest=None):return {**original(args,manifest),'timed_out':True}
    sandbox.command=timeout
    with pytest.raises(ClusterError):sandbox.preview(RESTART,copy.deepcopy(CURRENT))
    assert len(sandbox.commands)==1
