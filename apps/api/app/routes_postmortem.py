from typing import Literal

from fastapi import APIRouter, Depends
from .auth import User, require_role
from .deps import get_audit_service
from .routes_clusters import incident, get_registry, get_incident_store
from .routes_execution import get_execution_service
from .postmortem import build_postmortem

router = APIRouter(prefix='/api')

@router.get('/incidents/{incident_id}/postmortem')
def postmortem(incident_id: str, language: Literal['vi', 'en'] = 'vi', user: User = Depends(require_role('viewer')),
               registry=Depends(get_registry), store=Depends(get_incident_store),
               service=Depends(get_execution_service), audit=Depends(get_audit_service)):
    row = incident(incident_id, user, registry, store)
    markdown = build_postmortem(row, service.approvals.store.list(200), service.store, language)
    audit.record(user.username, 'incident.postmortem_exported', row['id'], {'evidence_hash':row['evidence_hash']})
    return {'incident_id':row['id'], 'markdown':markdown, 'draft':True}
