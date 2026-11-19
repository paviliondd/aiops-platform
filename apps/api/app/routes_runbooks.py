from functools import lru_cache
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from typing import Literal
from .auth import User,require_role
from .approvals import ApprovalError
from .clusters import ClusterError
from .config import settings
from .runbooks import RunbookService,PostgresRunbooks
from .routes_execution import get_execution_service
from .routes_clusters import get_incident_store,get_registry,incident
from .routes_approvals import view

router=APIRouter(prefix='/api/runbooks')

@lru_cache
def get_runbook_service():
    if not settings.runbooks_enabled:raise HTTPException(503,detail={'code':'runbooks_disabled'})
    return RunbookService(get_execution_service(),get_incident_store(),PostgresRunbooks(settings.database_url))

class Request(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    source_execution:str=Field(min_length=1,max_length=100)
    operation:Literal['save','replace','renew','disable','delete']='save'
    runbook_id:str|None=Field(default=None,max_length=100)
    ttl_days:int=Field(default=30,ge=1,le=90)

class Execute(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    expected_hash:str=Field(pattern=r'^[a-f0-9]{64}$')

class Reuse(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    incident_id:str=Field(min_length=1,max_length=100)


def checked(fn):
    try:return fn()
    except ClusterError as e:raise HTTPException(e.status,detail={'code':e.code}) from None
    except ApprovalError as e:raise HTTPException(e.http_status,detail={'code':e.code}) from None
    except Exception:raise HTTPException(503,detail={'code':'runbook_storage_unavailable'}) from None

@router.post('/proposals',status_code=201)
def propose(body:Request,user:User=Depends(require_role('admin')),service=Depends(get_runbook_service)):
    return checked(lambda:view(service.propose(body.source_execution,user,body.operation,body.runbook_id,body.ttl_days)))

@router.post('/executions/{approval_id}')
def execute(approval_id:str,body:Execute,user:User=Depends(require_role('admin')),service=Depends(get_runbook_service)):
    return checked(lambda:service.execute(approval_id,body.expected_hash,user))

@router.get('/suggestions/{incident_id}')
def suggestions(incident_id:str,user:User=Depends(require_role('viewer')),service=Depends(get_runbook_service),registry=Depends(get_registry),store=Depends(get_incident_store)):
    row=incident(incident_id,user,registry,store)
    return {'items':checked(lambda:service.suggestions(row,user))}

@router.post('/{runbook_id}/reuse',status_code=201)
def reuse(runbook_id:str,body:Reuse,user:User=Depends(require_role('operator')),service=Depends(get_runbook_service),registry=Depends(get_registry),store=Depends(get_incident_store)):
    row=incident(body.incident_id,user,registry,store)
    return checked(lambda:view(service.reuse(runbook_id,row,user)))

@router.get('/{runbook_id}')
def get(runbook_id:str,user:User=Depends(require_role('admin')),service=Depends(get_runbook_service)):
    return checked(lambda:service.get(runbook_id,user))
