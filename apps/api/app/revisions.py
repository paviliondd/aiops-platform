"""Resolve an exact retained Deployment revision without persisting Pod templates."""
import copy
from aiops_actions import content_hash
from .clusters import ClusterError, gitops_owner
from .explorer import controlled_by


def resolve_revision(reader, action, current):
    if action.kind != 'Deployment' or action.to_revision is None:
        raise ClusterError('explicit_deployment_revision_required', 422)
    if current['spec'].get('paused'):
        raise ClusterError('undo_target_paused', 409)
    matches = [rs for rs in reader.replicasets(action.namespace)
               if rs.get('metadata', {}).get('namespace') == action.namespace
               and controlled_by(rs, current['metadata']['uid'], 'Deployment')
               and rs.get('metadata', {}).get('annotations', {}).get('deployment.kubernetes.io/revision') == str(action.to_revision)]
    if len(matches) != 1:
        raise ClusterError('revision_missing_or_ambiguous', 409)
    rs = matches[0]
    if gitops_owner(rs):
        raise ClusterError('gitops_requires_pr', 409)
    template = copy.deepcopy(rs['spec']['template'])
    template.get('metadata', {}).get('labels', {}).pop('pod-template-hash', None)
    return {'uid': rs['metadata']['uid'], 'name': rs['metadata']['name'],
            'revision': action.to_revision, 'template_hash': content_hash(template)}, template
