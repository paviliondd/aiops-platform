"""Read-only Kubernetes investigation projections; no AI calls or mutation tools.

Independent implementation inspired by resource exploration patterns, not copied
from the reference project. Ownership is UID-based; labels are not proof of ownership.
"""
from datetime import datetime, timezone
import json
from aiops_scrubber import scrub_text
from .clusters import ClusterError, KINDS, gitops_owner


def text(value, limit=250):
    return scrub_text(str(value or '')[:limit])


def timestamp(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        return result.astimezone(timezone.utc).isoformat() if result.tzinfo else None
    except (AttributeError,ValueError,TypeError):
        return None


def number(value):
    return value if type(value) is int and value>=0 else None


def containers(obj):
    result=[]
    for c in obj.get('spec',{}).get('template',{}).get('spec',{}).get('containers',[])[:20]:
        resources=c.get('resources',{})
        result.append({'name':text(c.get('name')),'image':text(c.get('image'),500),
                       'resources':{k:{r:text(v,40) for r,v in resources.get(k,{}).items() if r in ('cpu','memory')}
                                    for k in ('requests','limits')}})
    return result


def workload_view(obj,kind):
    meta,spec,status=obj.get('metadata',{}),obj.get('spec',{}),obj.get('status',{})
    desired=number(status.get('desiredNumberScheduled')) if kind=='DaemonSet' else number(spec.get('replicas',1))
    ready=number(status.get('numberReady' if kind=='DaemonSet' else 'readyReplicas',0))
    generation,observed=number(meta.get('generation')),number(status.get('observedGeneration'))
    state='unknown'
    if generation is not None and observed is not None and observed>=generation and desired is not None and ready is not None:
        state='scaled_to_zero' if desired==0 else ('ready' if ready>=desired else 'needs_attention')
    elif generation is not None and observed is not None and observed<generation:
        state='progressing'
    return {'uid':text(meta.get('uid')), 'name':text(meta.get('name')), 'namespace':text(meta.get('namespace')),
            'kind':kind,'desired':desired,'ready':ready,'state':state,'created_at':timestamp(meta.get('creationTimestamp')),
            'generation':generation,'observed_generation':observed,'containers':containers(obj),
            'gitops':gitops_owner(obj),'helm_managed':meta.get('labels',{}).get('app.kubernetes.io/managed-by')=='Helm'}


def inventory(reader,namespace):
    reader.namespace(namespace)
    items,coverage=[],{}
    for kind in KINDS:
        try:
            items.extend(workload_view(obj,kind) for obj in reader.workloads(namespace,kind) if obj.get("metadata",{}).get("namespace")==namespace)
            coverage[kind]='available'
        except ClusterError as e:
            coverage[kind]=e.code
    return {'cluster_id':reader.cfg.id,'namespace':namespace,'observed_at':datetime.now(timezone.utc).isoformat(),
            'coverage':coverage,'partial':any(v!='available' for v in coverage.values()),
            'items':sorted(items,key=lambda x:(x['kind'],x['name']))}


def controlled_by(obj,uid,kind):
    return any(ref.get('controller') is True and ref.get('uid')==uid and ref.get('kind')==kind
               for ref in obj.get('metadata',{}).get('ownerReferences',[]))


def revision_view(obj):
    raw=obj.get('metadata',{}).get('annotations',{}).get('deployment.kubernetes.io/revision','')
    revision=int(raw) if isinstance(raw,str) and raw.isdigit() and len(raw)<10 else None
    return {'name':text(obj.get('metadata',{}).get('name')),'uid':text(obj.get('metadata',{}).get('uid')),
            'revision':revision,'created_at':timestamp(obj.get('metadata',{}).get('creationTimestamp')),
            'desired':number(obj.get('spec',{}).get('replicas',0)),
            'containers':containers(obj)}


def pod_node(obj):
    meta,status=obj.get('metadata',{}),obj.get('status',{})
    statuses=status.get('containerStatuses',[])[:20]
    reasons=[]
    for c in statuses:
        state=c.get('state',{})
        reason=state.get('waiting',{}).get('reason') or state.get('terminated',{}).get('reason')
        if reason: reasons.append(text(reason))
    return {'uid':text(meta.get('uid')),'name':text(meta.get('name')),'kind':'Pod',
            'state':'ready' if statuses and all(c.get('ready') is True for c in statuses) else 'not_ready',
            'reasons':reasons,'restarts':sum(number(c.get('restartCount')) or 0 for c in statuses)}


def investigate(reader,namespace,kind,name):
    reader.namespace(namespace);reader.name(name)
    current=reader.workload(namespace,kind,name)
    if current.get('metadata',{}).get('namespace')!=namespace or current.get('metadata',{}).get('name')!=name:
        raise ClusterError('target_response_mismatch',502)
    uid=current['metadata']['uid']
    coverage={'workload':'available','ReplicaSet':'not_applicable','Pod':'available'}
    sets=[]
    if kind=='Deployment':
        try:
            sets=[obj for obj in reader.replicasets(namespace) if obj.get("metadata",{}).get("namespace")==namespace and controlled_by(obj,uid,kind)]
            coverage['ReplicaSet']='available'
        except ClusterError as e: coverage['ReplicaSet']=e.code
    try: all_pods=reader.pods(namespace)
    except ClusterError as e:
        coverage['Pod']=e.code;all_pods=[]
    related=[];edges=[]
    for rs in sets:
        rid=rs['metadata']['uid']
        related.append({'uid':text(rid),'name':text(rs['metadata'].get('name')),'kind':'ReplicaSet','state':'observed'})
        edges.append({'from':text(uid),'to':text(rid),'relationship':'controls'})
    for pod in all_pods:
        if pod.get("metadata",{}).get("namespace")!=namespace: continue
        owner=next((rs['metadata']['uid'] for rs in sets if controlled_by(pod,rs['metadata']['uid'],'ReplicaSet')),None) if kind=='Deployment' else (uid if controlled_by(pod,uid,kind) else None)
        if owner:
            node=pod_node(pod);related.append(node)
            edges.append({'from':text(owner),'to':node['uid'],'relationship':'controls'})
    graph_nodes=[{'uid':text(uid),'name':text(name),'kind':kind,'state':workload_view(current,kind)['state']},*related]
    omitted=max(0,len(graph_nodes)-200)
    graph_nodes=graph_nodes[:200];shown={n['uid'] for n in graph_nodes}
    revisions=sorted([revision_view(rs) for rs in sets],key=lambda x:(x['revision'] or 0,x['created_at'] or ''),reverse=True)
    partial=any(v not in ('available','not_applicable') for v in coverage.values())
    return {'cluster_id':reader.cfg.id,'namespace':namespace,'observed_at':datetime.now(timezone.utc).isoformat(),
            'workload':workload_view(current,kind),'coverage':coverage,'partial':partial,
            'graph':{'nodes':graph_nodes,'edges':[e for e in edges if e['from'] in shown and e['to'] in shown],'omitted_nodes':omitted},
            'revisions':revisions[:50],'omitted_revisions':max(0,len(revisions)-50),
            'history_status':('partial' if coverage['ReplicaSet']!='available' else 'available') if kind=='Deployment' else 'not_supported',
            'history_note':'ReplicaSet creation times and revisions are a retained snapshot, not a complete audit of changes or proof of causation.'}
