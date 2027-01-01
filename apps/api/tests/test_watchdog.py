import copy
import json
import time
from types import SimpleNamespace
import httpx
import pytest
from app.watchdog import prometheus_values,recovery_verdict,verify_execution,approved_rollback
from app.clusters import ClusterError
from .test_execution import svc,execution_store,approve,AP,OP,ACTION,CURRENT,FakeReader
from .test_clusters import config


def test_metrics_good_and_bad(tmp_path):
    cfg=config(tmp_path).model_copy(update={'prometheus_url':'https://metrics.example','error_rate_query':'error{namespace="{namespace}"}','latency_query':'latency','max_error_rate':0.05})
    transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'status':'success','data':{'result':[{'value':[time.time(),'0.01']}]}}))
    assert prometheus_values(cfg,'shop','web',transport)['status']=='available'
    for value in ['NaN','Infinity','-1']:
        t=httpx.MockTransport(lambda req:httpx.Response(200,json={'status':'success','data':{'result':[{'value':[time.time(),value]}]}}))
        assert prometheus_values(cfg,'shop','web',t)['status']=='unavailable'
    stale=httpx.MockTransport(lambda req:httpx.Response(200,json={'status':'success','data':{'result':[{'value':[time.time()-999,'0.01']}]}}))
    assert prometheus_values(cfg,'shop','web',stale)['status']=='unavailable'


def test_recovery_needs_both_rollout_and_metrics(tmp_path):
    cfg=config(tmp_path)
    current=copy.deepcopy(CURRENT);current['metadata']['generation']=2
    current['status']={'observedGeneration':2,'availableReplicas':1,'readyReplicas':1,'updatedReplicas':1,'replicas':1}
    assert recovery_verdict(current,{'status':'unavailable'},cfg)=='unknown'
    good={'status':'available','error_rate':0.01,'latency_seconds':0.1}
    assert recovery_verdict(current,good,cfg)=='healthy'
    assert recovery_verdict(current,{**good,'error_rate':0.5},cfg)=='degraded'
    current['status']['availableReplicas']=0
    assert recovery_verdict(current,good,cfg)=='degraded'


def test_watchdog_no_implicit_rollback(svc):
    a=approve(svc);svc.execute(a.id,a.action_hash,AP)
    # Missing generation/metrics is unknown; it never grants rollback authority.
    result=verify_execution(svc,a.id)
    assert result['recovery']['verdict']=='unknown'
    assert len(svc.sandbox_factory.calls)==1


def test_rollback_requires_separate_approval_and_exact_inverse(svc):
    a=approve(svc);svc.execute(a.id,a.action_hash,AP)
    FakeReader.current['spec']['replicas']=2
    inverse={**ACTION,'replicas':1}
    rollback=svc.propose('local',inverse,OP)
    with pytest.raises(Exception): approved_rollback(svc,a.id,rollback.id,AP)
    svc.approvals.approve(rollback.id,user=AP.username,role=AP.role)
    assert approved_rollback(svc,a.id,rollback.id,AP)['state']=='succeeded'
    assert len(svc.sandbox_factory.calls)==2


def test_rollback_wrong_destination_or_replica_rejected(svc):
    a=approve(svc);svc.execute(a.id,a.action_hash,AP)
    FakeReader.current['spec']['replicas']=2
    wrong=approve(svc,{**ACTION,'replicas':5})
    with pytest.raises(ClusterError): approved_rollback(svc,a.id,wrong.id,AP)
    assert len(svc.sandbox_factory.calls)==1


def test_watchdog_rejects_configuration_changed_after_execution(svc):
    a=approve(svc);svc.execute(a.id,a.action_hash,AP)
    cfg=svc.registry.get('local')
    svc.registry.clusters['local']=cfg.model_copy(update={'max_error_rate':0.9})
    with pytest.raises(ClusterError) as error:verify_execution(svc,a.id)
    assert error.value.code=='watchdog_configuration_changed'


def test_rollback_cannot_cross_registry_configuration_versions(svc):
    a=approve(svc);svc.execute(a.id,a.action_hash,AP)
    FakeReader.current['spec']['replicas']=2
    cfg=svc.registry.get('local')
    svc.registry.clusters['local']=cfg.model_copy(update={'max_error_rate':0.9})
    rollback=approve(svc,{**ACTION,'replicas':1})
    with pytest.raises(ClusterError):approved_rollback(svc,a.id,rollback.id,AP)
    assert len(svc.sandbox_factory.calls)==1


def test_resource_rollback_requires_exact_old_values(svc):
    action={'type':'patch_resource','kind':'Deployment','namespace':'shop','name':'web',
            'patch':{'spec':{'template':{'spec':{'containers':[{'name':'web','resources':{'limits':{'memory':'128Mi'}}}]}}}}}
    forward=approve(svc,action);svc.execute(forward.id,forward.action_hash,AP)
    FakeReader.current['spec']['template']['spec']['containers'][0]['resources']['limits']['memory']='128Mi'
    wrong=copy.deepcopy(action);wrong['patch']['spec']['template']['spec']['containers'][0]['resources']['limits']['memory']='256Mi'
    bad=approve(svc,wrong)
    with pytest.raises(ClusterError):approved_rollback(svc,forward.id,bad.id,AP)
    inverse=copy.deepcopy(action);inverse['patch']['spec']['template']['spec']['containers'][0]['resources']['limits']['memory']='64Mi'
    good=approve(svc,inverse)
    assert approved_rollback(svc,forward.id,good.id,AP)['state']=='succeeded'


def test_resource_rollback_cannot_approximate_missing_original_field(svc):
    action={'type':'patch_resource','kind':'Deployment','namespace':'shop','name':'web',
            'patch':{'spec':{'template':{'spec':{'containers':[{'name':'web','resources':{'limits':{'cpu':'100m'}}}]}}}}}
    forward=approve(svc,action);svc.execute(forward.id,forward.action_hash,AP)
    rollback=approve(svc,action)
    with pytest.raises(ClusterError) as error:approved_rollback(svc,forward.id,rollback.id,AP)
    assert error.value.code=='rollback_resource_deletion_not_supported'


def test_rollback_requires_successful_forward_execution(svc):
    forward=approve(svc)
    rollback=approve(svc,{**ACTION,'replicas':1})
    with pytest.raises(ClusterError) as error:approved_rollback(svc,forward.id,rollback.id,AP)
    assert error.value.code=='forward_execution_required'


@pytest.mark.parametrize('change',[{'replicas':2},{'updatedReplicas':0},{'readyReplicas':0},{'observedGeneration':1}, {'conditions':[{'type':'Progressing','status':'False'}]}])
def test_old_available_pods_cannot_mask_failed_new_rollout(tmp_path,change):
    cfg=config(tmp_path);current=copy.deepcopy(CURRENT);current['metadata']['generation']=2
    current['status']={'observedGeneration':2,'availableReplicas':1,'readyReplicas':1,'updatedReplicas':1,'replicas':1,**change}
    assert recovery_verdict(current,{'status':'available','error_rate':0.01,'latency_seconds':0.1},cfg)=='degraded'


def test_missing_generation_never_healthy(tmp_path):
    assert recovery_verdict(copy.deepcopy(CURRENT),{'status':'available','error_rate':0.01,'latency_seconds':0.1},config(tmp_path))=='unknown'


def test_rollback_attachment_validation_is_non_consuming_and_hash_bound(svc):
    from app.watchdog import validate_rollback
    forward=approve(svc);svc.execute(forward.id,forward.action_hash,AP)
    FakeReader.current['spec']['replicas']=2
    inverse=approve(svc,{**ACTION,'replicas':1})
    assert validate_rollback(svc,forward.id,inverse.id,AP,inverse.action_hash).status=='approved'
    assert svc.approvals.get(inverse.id).status=='approved'
    with pytest.raises(ClusterError):validate_rollback(svc,forward.id,inverse.id,AP,'0'*64)
    with pytest.raises(ClusterError):validate_rollback(svc,forward.id,inverse.id,OP,inverse.action_hash)


def test_prometheus_private_ca_missing_fails_closed(tmp_path):
    cfg=config(tmp_path).model_copy(update={'prometheus_url':'https://metrics.example','error_rate_query':'errors','latency_query':'latency','prometheus_ca_file':str(tmp_path/'not-found-ca')})
    assert prometheus_values(cfg,'shop','web')['status']=='unavailable'


def test_a_new_metrics_address_does_not_stop_the_watch(svc):
    """Seen in real use: saving a Prometheus connection ended the ten minutes and took back the promised undo."""
    a=approve(svc);svc.execute(a.id,a.action_hash,AP)
    cfg=svc.registry.get('local')
    svc.registry.clusters['local']=cfg.model_copy(update={'prometheus_url':'https://prometheus.example','display_name':'Shop'})
    assert verify_execution(svc,a.id)['recovery']['verdict'] in ('unknown','healthy')
    svc.registry.clusters['local']=cfg.model_copy(update={'server':'https://another.example'})
    with pytest.raises(ClusterError) as error:verify_execution(svc,a.id)
    assert error.value.code=='watchdog_configuration_changed'


def test_approvals_of_older_versions_still_name_their_cluster(tmp_path):
    from aiops_actions import content_hash
    from app.clusters import binding_hash,same_cluster
    cfg=config(tmp_path);old=content_hash(cfg.model_dump(mode='json'))
    assert old!=binding_hash(cfg) and same_cluster(cfg,old) and same_cluster(cfg,binding_hash(cfg))
    assert not same_cluster(cfg.model_copy(update={'namespaces':('other',)}),old)
