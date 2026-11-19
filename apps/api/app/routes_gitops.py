from functools import lru_cache
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .auth import User,require_role
from .approvals import ApprovalError
from .clusters import ClusterError
from .config import settings
from .gitops import GitHub,GitOpsService,targets
from .routes_clusters import get_registry,get_incident_store,incident
from .routes_execution import get_execution_service
from .routes_approvals import view

router=APIRouter(prefix='/api/gitops')

@lru_cache
def get_gitops_service():
    try:
        service=get_execution_service()
        return GitOpsService(service.approvals,service.registry,service.store,service.audit,
            GitHub(settings.gitops_repository,settings.gitops_token_env),targets(settings.gitops_targets),settings.public_url)
    except ClusterError as e:raise HTTPException(e.status,detail={'code':e.code}) from None

class Proposal(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    incident_id:str=Field(min_length=1,max_length=100)
    action:dict

class Execute(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    expected_hash:str=Field(pattern=r'^[a-f0-9]{64}$')

@router.get('/targets')
def list_targets(user:User=Depends(require_role('viewer')),registry=Depends(get_registry)):
    result=[]
    try:
        for target in targets(settings.gitops_targets).values():
            try:
                cfg=registry.get(target['cluster_id'],user)
                if target['namespace'] in cfg.namespaces:result.append({k:target[k] for k in ('id','cluster_id','kind','namespace','name')})
            except ClusterError:continue
        return {'items':result}
    except ClusterError as e:raise HTTPException(e.status,detail={'code':e.code}) from None

@router.post('/targets/{target_id}/proposals',status_code=201)
def propose(target_id:str,body:Proposal,user:User=Depends(require_role('operator')),registry=Depends(get_registry),store=Depends(get_incident_store),service=Depends(get_gitops_service)):
    try:
        row=incident(body.incident_id,user,registry,store)
        return view(service.propose(target_id,body.action,row,user))
    except ClusterError as e:raise HTTPException(e.status,detail={'code':e.code}) from None
    except ApprovalError as e:raise HTTPException(e.http_status,detail={'code':e.code}) from None
    except ValueError:raise HTTPException(422,detail={'code':'invalid_action'}) from None

@router.post('/executions/{approval_id}')
def execute(approval_id:str,body:Execute,user:User=Depends(require_role('approver')),service=Depends(get_gitops_service)):
    try:return service.execute(approval_id,body.expected_hash,user)
    except ClusterError as e:raise HTTPException(e.status,detail={'code':e.code}) from None
    except ApprovalError as e:raise HTTPException(e.http_status,detail={'code':e.code}) from None
