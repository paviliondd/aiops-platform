import asyncio
import json
from dataclasses import asdict
from temporalio.client import Client
from app.auth import User
from app.routes_execution import get_execution_service
from app.temporal_worker import ExecuteWorkflow

async def main():
    svc=get_execution_service()
    op=User('lab-operator','lab-operator',None,['operator'],'operator')
    ap=User('lab-approver','lab-approver',None,['approver'],'approver')
    a=svc.propose('lab',{'type':'scale','kind':'Deployment','namespace':'aiops-lab','name':'web','replicas':3},op)
    svc.approvals.approve(a.id,user=ap.username,role=ap.role)
    client=await Client.connect('localhost:7233')
    result=await client.execute_workflow(ExecuteWorkflow.run,{'approval_id':a.id,'expected_hash':a.action_hash,'actor':asdict(ap)},id='execution-'+a.id,task_queue='aiops-execution')
    assert result['state']=='succeeded'
    from app.clusters import KubeReader
    current=KubeReader(svc.registry.get('lab')).workload('aiops-lab','Deployment','web')
    assert current['spec']['replicas']==3
    print(json.dumps({'workflow_id':'execution-'+a.id,'state':result['state'],'replicas_verified':3}))

asyncio.run(main())
