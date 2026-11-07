"""Start with python -m app.temporal_worker. Temporal contains no credentials/prompts."""
from __future__ import annotations
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from temporalio import activity, workflow
from temporalio.common import RetryPolicy

@workflow.defn
class ExecuteWorkflow:
    @workflow.run
    async def run(self, request: dict) -> dict:
        # No automatic repeat of side effects after a lost activity completion.
        # Durable execution store retains the claim; operator reconciles unknowns.
        result = await workflow.execute_activity('execute_bound_action',request,start_to_close_timeout=timedelta(seconds=120),
                                               retry_policy=RetryPolicy(maximum_attempts=1))
        if result['state'] != 'succeeded': return result
        await workflow.sleep(180)
        result = await workflow.execute_activity('verify_bound_action', request, start_to_close_timeout=timedelta(seconds=45), retry_policy=RetryPolicy(maximum_attempts=1))
        if result.get('recovery',{}).get('verdict') == 'degraded' and request.get('rollback_approval_id'):
            result['rollback'] = await workflow.execute_activity('rollback_bound_action', request, start_to_close_timeout=timedelta(seconds=120), retry_policy=RetryPolicy(maximum_attempts=1))
        return result

@activity.defn(name='verify_bound_action')
def verify_bound_action(request: dict) -> dict:
    from .routes_execution import get_execution_service
    from .watchdog import verify_execution
    return verify_execution(get_execution_service(), request['approval_id'])

@activity.defn(name='rollback_bound_action')
def rollback_bound_action(request: dict) -> dict:
    from .auth import User
    from .routes_execution import get_execution_service
    from .watchdog import approved_rollback
    return approved_rollback(get_execution_service(),request['approval_id'],request['rollback_approval_id'],User(**request['actor']))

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
        worker=Worker(client,task_queue='aiops-execution',workflows=[ExecuteWorkflow],activities=[execute_bound_action,verify_bound_action,rollback_bound_action],activity_executor=executor)
        await worker.run()

if __name__=='__main__': asyncio.run(main())
