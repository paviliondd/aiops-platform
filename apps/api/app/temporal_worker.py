"""Start with python -m app.temporal_worker. Temporal contains no credentials/prompts."""
from __future__ import annotations
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from temporalio import activity, workflow
from temporalio.common import RetryPolicy

@workflow.defn
class ExecuteWorkflow:
    def __init__(self):
        self._rollback = None

    @workflow.signal
    async def attach_rollback(self, candidate: dict):
        # API validates scope/approval first; activity revalidates hash/TTL/OPA at use.
        self._rollback = candidate

    @workflow.query
    def rollback_attachment(self) -> dict | None:
        if self._rollback is None:return None
        return {k:self._rollback[k] for k in ('approval_id','expected_hash')}

    @workflow.run
    async def run(self, request: dict) -> dict:
        # No automatic repeat of side effects after a lost activity completion.
        # Durable execution store retains the claim; operator reconciles unknowns.
        result = await workflow.execute_activity('execute_bound_action',request,start_to_close_timeout=timedelta(seconds=120),
                                               retry_policy=RetryPolicy(maximum_attempts=1))
        if result['state'] != 'succeeded': return result
        if workflow.patched('ten-minute-window'):
            for _ in range(12):
                await workflow.sleep(60)
                result = await workflow.execute_activity('watch_bound_action', request, start_to_close_timeout=timedelta(seconds=45), retry_policy=RetryPolicy(maximum_attempts=1))
                if result.get('recovery'): break
            if result.get('recovery',{}).get('verdict') == 'degraded' and self._rollback is None:
                return await workflow.execute_activity('undo_bound_action', request, start_to_close_timeout=timedelta(seconds=120), retry_policy=RetryPolicy(maximum_attempts=1))
        else:
            await workflow.sleep(180)
            result = await workflow.execute_activity('verify_bound_action', request, start_to_close_timeout=timedelta(seconds=45), retry_policy=RetryPolicy(maximum_attempts=1))
        if result.get('recovery',{}).get('verdict') == 'degraded' and self._rollback is not None:
            rollback_request={**request,'rollback_approval_id':self._rollback['approval_id'],'rollback_expected_hash':self._rollback['expected_hash'],'actor':self._rollback['actor']}
            result['rollback'] = await workflow.execute_activity('rollback_bound_action', rollback_request, start_to_close_timeout=timedelta(seconds=120), retry_policy=RetryPolicy(maximum_attempts=1))
        return result

@activity.defn(name='verify_bound_action')
def verify_bound_action(request: dict) -> dict:
    from .routes_execution import get_execution_service
    from .watchdog import verify_execution
    return verify_execution(get_execution_service(), request['approval_id'])

@activity.defn(name='watch_bound_action')
def watch_bound_action(request: dict) -> dict:
    from .recovery import watch
    from .routes_execution import get_execution_service
    return watch(get_execution_service(), request['approval_id'])

@activity.defn(name='undo_bound_action')
def undo_bound_action(request: dict) -> dict:
    from .recovery import undo
    from .routes_execution import get_execution_service
    return undo(get_execution_service(), request['approval_id'])

@activity.defn(name='rollback_bound_action')
def rollback_bound_action(request: dict) -> dict:
    from .auth import User
    from .routes_execution import get_execution_service
    from .watchdog import approved_rollback
    service=get_execution_service()
    result=approved_rollback(service,request['approval_id'],request['rollback_approval_id'],User(**request['actor']),request.get('rollback_expected_hash'))
    forward=service.store.get(request['approval_id'])
    forward['rollback']={'approval_id':request['rollback_approval_id'],'state':result['state']}
    service.store.save(request['approval_id'],forward)
    return result

@activity.defn(name='execute_bound_action')
def execute_bound_action(request: dict) -> dict:
    from .auth import User
    from .routes_execution import get_execution_service
    user=User(**request['actor'])
    return get_execution_service().execute(request['approval_id'],request['expected_hash'],user)

async def main():
    from temporalio.client import Client
    from temporalio.worker import Worker
    from .config import settings
    client=await Client.connect(settings.temporal_address)
    with ThreadPoolExecutor(max_workers=4) as executor:
        worker=Worker(client,task_queue=settings.execution_task_queue,workflows=[ExecuteWorkflow],activities=[watch_bound_action,undo_bound_action,execute_bound_action,verify_bound_action,rollback_bound_action],activity_executor=executor)
        await worker.run()

if __name__=='__main__': asyncio.run(main())
