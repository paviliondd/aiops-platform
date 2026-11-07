"""Recovery verification. Missing metrics is unknown, never a healthy verdict.

Rollback requires a separate, exact, still-valid bound approval and reuses the
same execution gate. It has no implicit authority to write to Kubernetes.
"""
import math
import httpx
from .clusters import ClusterError, KubeReader
from aiops_actions import content_hash


def prometheus_values(cfg, namespace, name, transport=None):
    if not cfg.prometheus_url or not cfg.error_rate_query or not cfg.latency_query:
        return {'status':'unavailable','reason':'metrics_not_configured'}
    values={}
    try:
        with httpx.Client(timeout=5,trust_env=False,follow_redirects=False,transport=transport) as client:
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


def recovery_verdict(workload,metrics,cfg):
    status=workload.get('status',{});spec=workload['spec'];meta=workload['metadata']
    desired=spec.get('replicas',status.get('desiredNumberScheduled',1))
    available=status.get('availableReplicas',status.get('numberAvailable',0))
    observed=status.get('observedGeneration',0)>=meta.get('generation',0)
    if not observed or available<desired:
        return 'degraded'
    if metrics['status']!='available': return 'unknown'
    if metrics['error_rate']>cfg.max_error_rate or metrics['latency_seconds']>cfg.max_latency_seconds:
        return 'degraded'
    return 'healthy'


def verify_execution(service,approval_id):
    a=service.approvals.get(approval_id);binding=a.doc()['binding']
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


def approved_rollback(service,forward_id,rollback_id,user):
    forward=service.approvals.get(forward_id);original=forward.doc()['actions'][0]
    rollback=service.approvals.get(rollback_id);inverse=rollback.doc()['actions'][0]
    fb=forward.doc()['binding'];rb=rollback.doc().get('binding',{})
    # Initial automatic inverse is scale only. Arbitrary rollback or another target
    # is never accepted, even if it has an otherwise valid approval.
    if (original['type']!='scale' or inverse.get('type')!='scale' or
        inverse.get('replicas')!=fb['snapshot']['replicas'] or
        any(inverse.get(k)!=original[k] for k in ('kind','namespace','name')) or
        rb.get('cluster_id')!=fb['cluster_id'] or rb.get('registry_hash')!=fb['registry_hash'] or rb.get('target',{}).get('uid')!=fb['target']['uid']):
        raise ClusterError('rollback_scope_mismatch',409)
    service.audit.record('watchdog','execution.rollback_requested',forward_id,{'rollback_approval_id':rollback_id})
    return service.execute(rollback_id,rollback.action_hash,user)
