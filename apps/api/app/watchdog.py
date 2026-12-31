"""Recovery verification. Missing metrics is unknown, never a healthy verdict.

Rollback requires a separate, exact, still-valid bound approval and reuses the
same execution gate. It has no implicit authority to write to Kubernetes.
"""
import math
import re
import ssl
from datetime import datetime, timezone
import httpx
from .clusters import ClusterError, KubeReader
from aiops_actions import content_hash, parse_action
from .prom import headers


def prometheus_values(cfg, namespace, name, transport=None):
    if not cfg.prometheus_url or not cfg.error_rate_query or not cfg.latency_query:
        return {'status':'unavailable','reason':'metrics_not_configured'}
    values={}
    try:
        context=ssl.create_default_context(cafile=cfg.prometheus_ca_file) if cfg.prometheus_ca_file else True
        with httpx.Client(timeout=5,trust_env=False,follow_redirects=False,transport=transport,verify=context,headers=headers(cfg)) as client:
            for field,template in [('error_rate',cfg.error_rate_query),('latency_seconds',cfg.latency_query)]:
                query=template.replace('{namespace}',namespace).replace('{name}',name)
                with client.stream('GET',cfg.prometheus_url.rstrip('/')+'/api/v1/query',params={'query':query}) as response:
                    response.raise_for_status()
                    body=bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body)>32000: raise ValueError('oversize')
                import json
                data=json.loads(body)
                if data.get('status')!='success': raise ValueError('bad result')
                rows=data['data']['result']
                if len(rows)!=1: raise ValueError('ambiguous result')
                timestamp,value=rows[0]['value']
                import time
                if abs(time.time()-float(timestamp))>120: raise ValueError('stale metric')
                value=float(value)
                if not math.isfinite(value) or value<0: raise ValueError('invalid value')
                values[field]=value
        return {'status':'available',**values}
    except Exception:
        return {'status':'unavailable','reason':'metrics_query_failed'}


RESOURCE_QUERIES = {
    "memory_max_bytes_1h": 'max by (container) (max_over_time(container_memory_working_set_bytes{SELECTOR}[1h]))',
    "memory_limit_bytes": 'max by (container) (kube_pod_container_resource_limits{SELECTOR,resource="memory"})',
    "cpu_cores_avg_10m": 'max by (container) (rate(container_cpu_usage_seconds_total{SELECTOR}[10m]))',
    "cpu_throttled_ratio_10m": 'max by (container) (rate(container_cpu_cfs_throttled_periods_total{SELECTOR}[10m]) / rate(container_cpu_cfs_periods_total{SELECTOR}[10m]))',
}


def resource_metrics(cfg, namespace, pod, transport=None):
    """Per-container usage from standard cAdvisor and kube-state-metrics series. Missing series are simply absent."""
    if not cfg.prometheus_url:
        return {}
    if not re.fullmatch(r'[a-z0-9.-]{1,253}', namespace) or not re.fullmatch(r'[a-z0-9.-]{1,253}', pod):
        return {}
    selector=f'namespace="{namespace}",pod="{pod}",container!="",container!="POD"'
    result={}
    try:
        context=ssl.create_default_context(cafile=cfg.prometheus_ca_file) if cfg.prometheus_ca_file else True
        with httpx.Client(timeout=5,trust_env=False,follow_redirects=False,transport=transport,verify=context,headers=headers(cfg)) as client:
            for name,query in RESOURCE_QUERIES.items():
                response=client.get(cfg.prometheus_url.rstrip('/')+'/api/v1/query',params={'query':query.replace('SELECTOR',selector)})
                if response.status_code!=200 or len(response.content)>32000:continue
                for row in response.json().get('data',{}).get('result',[])[:10]:
                    value=float(row['value'][1])
                    if math.isfinite(value):result.setdefault(str(row['metric'].get('container','?'))[:63],{})[name]=round(value,4)
    except Exception:
        return result
    return result


def recovery_verdict(workload,metrics,cfg):
    status=workload.get('status',{});spec=workload['spec'];meta=workload['metadata']
    generation, observed = meta.get('generation'), status.get('observedGeneration')
    if type(generation) is not int or type(observed) is not int:
        return 'unknown'
    if observed < generation:
        return 'degraded'
    if workload.get('kind') == 'DaemonSet':
        desired= status.get('desiredNumberScheduled')
        counters=(status.get('numberAvailable',0),status.get('numberReady',0),status.get('updatedNumberScheduled',0))
    else:
        desired=spec.get('replicas',1)
        counters=(status.get('availableReplicas',0),status.get('readyReplicas',0),status.get('updatedReplicas',0))
        if status.get('replicas',0) != desired:
            return 'degraded'
        if workload.get('kind') == 'StatefulSet':
            if not status.get('currentRevision') or not status.get('updateRevision'):
                return 'unknown'
            if status['currentRevision'] != status['updateRevision']:
                return 'degraded'
        if status.get('unavailableReplicas',0) != 0:
            return 'degraded'
    if type(desired) is not int or desired <= 0:
        return 'unknown'
    if any(type(value) is not int or value < desired for value in counters):
        return 'degraded'
    if any(c.get('type') == 'Progressing' and c.get('status') == 'False' for c in status.get('conditions',[])):
        return 'degraded'
    if metrics['status']!='available': return 'unknown'
    if metrics['error_rate']>cfg.max_error_rate or metrics['latency_seconds']>cfg.max_latency_seconds:
        return 'degraded'
    return 'healthy'


def verify_execution(service,approval_id):
    a=service.approvals.get(approval_id);binding=a.doc()['binding']
    if binding.get('route') not in (None,'hotfix'):raise ClusterError('not_a_hotfix_execution',409)
    cfg=service.registry.get(binding['cluster_id'])
    if content_hash(cfg.model_dump(mode="json")) != binding["registry_hash"]:
        raise ClusterError("watchdog_configuration_changed",409)
    action=a.doc()['actions'][0]
    workload=service.reader_factory(cfg).workload(action['namespace'],action['kind'],action['name'])
    if workload['metadata']['uid']!=binding['target']['uid']:
        raise ClusterError('watchdog_target_replaced',409)
    metrics=prometheus_values(cfg,action['namespace'],action['name'])
    verdict=recovery_verdict(workload,metrics,cfg)
    service.audit.record('watchdog','execution.recovery_'+verdict,a.id,{'metrics_status':metrics['status']})
    row=service.store.get(a.id)
    row['recovery']={'verdict':verdict,'metrics':metrics}
    service.store.save(a.id,row)
    return row


def validate_rollback(service,forward_id,rollback_id,user,expected_hash=None):
    forward=service.approvals.get(forward_id);original=forward.doc()['actions'][0]
    rollback=service.approvals.get(rollback_id);inverse=rollback.doc()['actions'][0]
    fb=forward.doc().get('binding',{});rb=rollback.doc().get('binding',{})
    if not fb or not rb:raise ClusterError('bound_approval_required',409)
    if fb.get('route') not in (None,'hotfix') or rb.get('route') not in (None,'hotfix'):raise ClusterError('rollback_scope_mismatch',409)
    cfg=service.registry.get(fb['cluster_id'],user)
    if user.role not in ('approver','admin') or not cfg.allows(original['namespace']):
        raise ClusterError('rollback_forbidden',403)
    if content_hash(cfg.model_dump(mode='json')) != fb['registry_hash']:
        raise ClusterError('rollback_configuration_changed',409)
    if expected_hash is not None and expected_hash != rollback.action_hash:
        raise ClusterError('rollback_hash_mismatch',409)
    if content_hash(rollback.doc()) != rollback.action_hash:
        raise ClusterError('rollback_payload_changed',409)
    service.approvals._require_open(rollback,datetime.now(timezone.utc),expect='approved')
    forward_row = service.store.get(forward_id)
    if not forward_row or forward_row.get('state') != 'succeeded':
        raise ClusterError('forward_execution_required', 409)
    expected = None
    if original['type'] == 'scale':
        expected = {**original, 'replicas': fb['snapshot']['replicas']}
    elif original['type'] == 'patch_resource':
        snapshot = {c['name']: c['resources'] for c in fb['snapshot']['resources']}
        patches = []
        for container in original['patch']['spec']['template']['spec']['containers']:
            resources = {}
            for category, values in container['resources'].items():
                resources[category] = {}
                for resource in values:
                    old = snapshot.get(container['name'], {}).get(category, {}).get(resource)
                    if old is None:
                        # Current schema cannot express deletion; never approximate an inverse.
                        raise ClusterError('rollback_resource_deletion_not_supported', 409)
                    resources[category][resource] = old
            patches.append({'name': container['name'], 'resources': resources})
        expected = {**original, 'patch': {'spec': {'template': {'spec': {'containers': patches}}}}}
    if (expected is None or content_hash(parse_action(inverse)) != content_hash(parse_action(expected)) or
        rb.get('cluster_id') != fb['cluster_id'] or rb.get('registry_hash') != fb['registry_hash'] or
        rb.get('target', {}).get('uid') != fb['target']['uid']):
        raise ClusterError('rollback_scope_mismatch',409)
    return rollback


def approved_rollback(service,forward_id,rollback_id,user,expected_hash=None):
    rollback=validate_rollback(service,forward_id,rollback_id,user,expected_hash)
    service.audit.record('watchdog','execution.rollback_requested',forward_id,{'rollback_approval_id':rollback_id})
    return service.execute(rollback_id,expected_hash or rollback.action_hash,user)
