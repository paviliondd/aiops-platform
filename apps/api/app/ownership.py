"""Bounded controller UID resolution for incident context; never infer from names/labels."""
from .clusters import ClusterError,gitops_owner,KINDS


def pod_owner(reader,pod):
    namespace=pod['metadata']['namespace'];reader.namespace(namespace)
    current=pod;markers=set(gitops_owner(pod))
    for _ in range(3):
        refs=[r for r in current.get('metadata',{}).get('ownerReferences',[]) if r.get('controller') is True]
        if not refs:return {'status':'unowned','gitops':sorted(markers)}
        if len(refs)!=1:return {'status':'unavailable','reason':'ambiguous_controller','gitops':sorted(markers)}
        ref=refs[0]
        if ref.get('apiVersion') != 'apps/v1' or not ref.get('name') or not ref.get('uid'):
            return {'status':'unavailable','reason':'invalid_controller_reference','gitops':sorted(markers)}
        try:
            if ref.get('kind')=='ReplicaSet':
                matches=[r for r in reader.replicasets(namespace) if r.get('metadata',{}).get('namespace')==namespace and r['metadata'].get('uid')==ref.get('uid') and r['metadata'].get('name')==ref.get('name')]
                if len(matches)!=1:raise ClusterError('owner_uid_mismatch')
                current=matches[0];markers.update(gitops_owner(current));continue
            if ref.get('kind') not in KINDS:
                return {'status':'unavailable','reason':'unsupported_controller','gitops':sorted(markers)}
            current=reader.workload(namespace,ref['kind'],ref['name'])
            meta=current.get('metadata',{})
            if meta.get('uid')!=ref.get('uid') or meta.get('name')!=ref['name'] or meta.get('namespace')!=namespace:
                raise ClusterError('owner_uid_mismatch')
            markers.update(gitops_owner(current))
            return {'status':'available','workload':{'kind':ref['kind'],'name':meta['name'],'uid':meta['uid']},'gitops':sorted(markers)}
        except ClusterError as error:
            return {'status':'unavailable','reason':error.code,'gitops':sorted(markers)}
    return {'status':'unavailable','reason':'owner_chain_limit','gitops':sorted(markers)}


def check_incident_target(evidence, current, kind, name):
    """Keep a linked proposal on the controller identified by the incident."""
    owner = evidence.get("owner")
    if owner is None:
        # Older incidents did not record controller identity.
        return
    workload = owner.get("workload")
    if owner.get("status") != "available" or not workload or not workload.get("uid"):
        raise ClusterError("incident_owner_unresolved", 409)
    if (workload["kind"], workload["name"], workload["uid"]) != (
        kind, name, current.get("metadata", {}).get("uid"),
    ):
        raise ClusterError("incident_workload_changed", 409)
