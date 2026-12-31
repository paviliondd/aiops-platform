from dataclasses import asdict
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from temporalio.client import Client
from temporalio.exceptions import WorkflowAlreadyStartedError

from .approvals import ApprovalError
from .auth import User, require_role
from .clusters import ClusterError, check_document
from .config import settings
from .deps import get_approval_service, get_audit_service, _approval_store, _audit_store, _policy_client
from .audit import AuditService
from .approvals import ApprovalService
from .execution import ExecutionService, PostgresExecutionStore
from .routes_clusters import get_registry, checked, reader_for, incident, get_incident_store
from .routes_approvals import view
from .temporal_worker import ExecuteWorkflow

router=APIRouter(prefix='/api')

@lru_cache
def get_execution_service():
    audit=AuditService(_audit_store())
    options={}
    if settings.execution_backend=='inline':
        from .direct_execution import DirectKube
        options['sandbox_factory']=DirectKube
    return ExecutionService(ApprovalService(_approval_store(),audit,_policy_client().evaluate),get_registry(),PostgresExecutionStore(settings.database_url),audit,incidents=get_incident_store(),**options)

class ProposalBody(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    action: dict[str,Any]
    incident_id: str | None = Field(default=None, max_length=100)
    auto_rollback: bool = False  # approve the exact inverse together with the change; it runs when the workload stays unhealthy

class DispatchBody(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    rollback_approval_id: str | None = Field(default=None, max_length=100)
    expected_hash: str = Field(pattern=r'^[a-f0-9]{64}$')

@router.post('/clusters/{cluster_id}/proposals',status_code=201)
def propose(cluster_id: str,body: ProposalBody,user: User=Depends(require_role('operator')),service=Depends(get_execution_service), registry=Depends(get_registry), incidents=Depends(get_incident_store)):
    try:
        evidence = None
        if body.incident_id is not None:
            row = incident(body.incident_id, user, registry, incidents)
            if row["cluster_id"] != cluster_id or row["namespace"] != body.action.get("namespace"):
                raise ClusterError("incident_proposal_scope_mismatch", 409)
            evidence = row["evidence"]
        a=service.propose(cluster_id,body.action,user,incident_id=body.incident_id,incident_evidence=evidence,auto_rollback=body.auto_rollback)
        return {**view(a),'binding':a.doc()['binding']}
    except ClusterError as e: raise HTTPException(e.status,detail={'code':e.code})
    except ApprovalError as e: raise HTTPException(e.http_status,detail={'code':e.code})
    except ValueError: raise HTTPException(422,detail={'code':'invalid_action'}) from None

@router.post('/executions/{approval_id}',status_code=202)
async def dispatch(approval_id: str,body: DispatchBody,user: User=Depends(require_role('approver')),service=Depends(get_execution_service)):
    try:
        if body.rollback_approval_id is not None:raise ClusterError('attach_rollback_after_forward',422)
        a=service.approvals.get(approval_id)
        binding=a.doc().get('binding')
        if not binding or a.action_hash!=body.expected_hash: raise ClusterError('bound_approval_required',409)
        if binding.get('route') not in (None,'hotfix'):raise ClusterError('use_gitops_execution',409)
        check_document(service.registry,user,a.doc())
        # Check status before queueing; worker rechecks everything including TTL/policy.
        from datetime import datetime, timezone
        service.approvals._require_open(a,datetime.now(timezone.utc),expect='approved')
        service.audit.record(user.username,'execution.dispatch_requested',a.id,{'action_hash':a.action_hash})
        if settings.execution_backend=='inline':
            # Off the event loop: the Kubernetes call blocks. The recovery check follows in the background.
            row=await run_in_threadpool(service.execute,a.id,body.expected_hash,user)
            return {'workflow_id':None,'approval_id':a.id,'state':row['state']}
        client=await Client.connect(settings.temporal_address)
        handle=await client.start_workflow(ExecuteWorkflow.run,{'approval_id':a.id,'expected_hash':body.expected_hash,'actor':asdict(user),'rollback_approval_id':body.rollback_approval_id},id='execution-'+a.id,task_queue=settings.execution_task_queue)
        return {'workflow_id':handle.id,'approval_id':a.id,'state':'queued'}
    except WorkflowAlreadyStartedError: raise HTTPException(409,detail={'code':'execution_already_dispatched'}) from None
    except ClusterError as e: raise HTTPException(e.status,detail={'code':e.code}) from None
    except ApprovalError as e: raise HTTPException(e.http_status,detail={'code':e.code}) from None
    except Exception: raise HTTPException(503,detail={'code':'workflow_dispatch_unavailable'}) from None

@router.get('/executions/{approval_id}')
def result(approval_id: str,user: User=Depends(require_role('viewer')),service=Depends(get_execution_service)):
    try:
        a=service.approvals.get(approval_id)
        binding=a.doc().get('binding')
        if not binding: raise ClusterError('bound_approval_required',404)
        check_document(service.registry,user,a.doc())
        return service.store.get(a.id) or {'approval_id':a.id,'state':'not_claimed'}
    except ClusterError as e: raise HTTPException(e.status,detail={'code':e.code}) from None
    except ApprovalError as e: raise HTTPException(e.http_status,detail={'code':e.code}) from None


class AttachRollbackBody(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    rollback_approval_id: str = Field(min_length=1,max_length=100)
    expected_hash: str = Field(pattern=r'^[a-f0-9]{64}$')

@router.post('/executions/{approval_id}/rollback-approval',status_code=202)
async def attach_rollback(approval_id: str,body: AttachRollbackBody,user: User=Depends(require_role('approver')),service=Depends(get_execution_service)):
    from .watchdog import validate_rollback
    try:
        rollback=validate_rollback(service,approval_id,body.rollback_approval_id,user,body.expected_hash)
        service.audit.record(user.username,'execution.rollback_attach_requested',approval_id,{'rollback_approval_id':rollback.id,'action_hash':rollback.action_hash})
        if settings.execution_backend=='inline':
            row=service.store.get(approval_id)
            if row.get('recovery'):raise ClusterError('recovery_already_verified',409)
            row['attached_rollback']={'approval_id':rollback.id,'expected_hash':body.expected_hash,'actor':asdict(user)}
            service.store.save(approval_id,row)
            service.audit.record(user.username,'execution.rollback_attached',approval_id,{'rollback_approval_id':rollback.id,'action_hash':rollback.action_hash})
            return {'approval_id':approval_id,'rollback_approval_id':rollback.id,'state':'attached'}
        client=await Client.connect(settings.temporal_address)
        handle=client.get_workflow_handle('execution-'+approval_id)
        await handle.signal(ExecuteWorkflow.attach_rollback,{'approval_id':rollback.id,'expected_hash':body.expected_hash,'actor':asdict(user)})
        service.audit.record(user.username,'execution.rollback_attached',approval_id,{'rollback_approval_id':rollback.id,'action_hash':rollback.action_hash})
        return {'approval_id':approval_id,'rollback_approval_id':rollback.id,'state':'attached'}
    except ClusterError as e:raise HTTPException(e.status,detail={'code':e.code}) from None
    except ApprovalError as e:raise HTTPException(e.http_status,detail={'code':e.code}) from None
    except Exception:raise HTTPException(503,detail={'code':'rollback_attach_unavailable'}) from None
