from fastapi import APIRouter, Depends
from .auth import User, require_role
from .config import settings
from .deps import get_audit_service, get_llm_gateway
from .notifications import get_notifier
import os
from urllib.parse import urlsplit
from .gitops import targets
from .clusters import ClusterError

router=APIRouter(prefix='/api')

@router.get('/integrations/status')
def status(user: User=Depends(require_role('admin')),audit=Depends(get_audit_service),gateway=Depends(get_llm_gateway)):
    audit.record(user.username,'integrations.status_read','',{})
    try:
        origin=urlsplit(settings.public_url)
        ready=bool(settings.gitops_repository and targets(settings.gitops_targets) and os.environ.get(settings.gitops_token_env) and origin.scheme=='https' and origin.hostname and not origin.username and not origin.password and origin.path in ('','/') and not origin.query and not origin.fragment)
    except (ClusterError,ValueError):ready=False
    return {'llm':gateway.status(), 'notifications':get_notifier().status(),
            'gitops':{'repository':settings.gitops_repository or None,'pr_execution_enabled':ready,'live_verified':False},
            'on_call':{'voice_enabled':False,'escalation_enabled':False}}

@router.get('/notifications/outbox')
def outbox_status(user:User=Depends(require_role('admin')),audit=Depends(get_audit_service)):
    from .routes_clusters import get_incident_store
    from fastapi import HTTPException
    audit.record(user.username,'notification.outbox_status_read','',{})
    try:
        return {'enabled':settings.notification_outbox_enabled,'counts':get_incident_store().outbox.counts(),
                'max_attempts':3,'ambiguous_delivery':'unknown_no_retry','acknowledgement_enabled':False,'voice_enabled':False}
    except Exception:raise HTTPException(503,detail={'code':'notification_outbox_unavailable'}) from None
