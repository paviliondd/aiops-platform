from fastapi import APIRouter, Depends
from .auth import User, require_role
from .config import settings
from .deps import get_audit_service, get_llm_gateway
from .notifications import get_notifier

router=APIRouter(prefix='/api')

@router.get('/integrations/status')
def status(user: User=Depends(require_role('admin')),audit=Depends(get_audit_service),gateway=Depends(get_llm_gateway)):
    audit.record(user.username,'integrations.status_read','',{})
    return {'llm':gateway.status(), 'notifications':get_notifier().status(),
            'gitops':{'repository':settings.gitops_repository or None,'pr_execution_enabled':False},
            'on_call':{'voice_enabled':False,'escalation_enabled':False}}
