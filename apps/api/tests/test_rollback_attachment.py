import copy
from fastapi.testclient import TestClient
from app import main
from app.routes_execution import get_execution_service
from .test_execution import svc,execution_store,approve,AP,OP,ACTION,FakeReader
from .helpers import bearer,make_token


def test_attachment_route_checks_actor_hash_scope_before_temporal(svc,monkeypatch):
    from app import routes_execution
    calls=[]
    class Handle:
        async def signal(self,definition,payload):calls.append(payload)
    class Client:
        @staticmethod
        async def connect(address):return Client()
        def get_workflow_handle(self,identity):return Handle()
    monkeypatch.setattr(routes_execution,'Client',Client)
    main.app.dependency_overrides[get_execution_service]=lambda:svc
    f=approve(svc);svc.execute(f.id,f.action_hash,AP);FakeReader.current['spec']['replicas']=2
    inverse=approve(svc,{**ACTION,'replicas':1})
    client=TestClient(main.app);url=f'/api/executions/{f.id}/rollback-approval'
    body={'rollback_approval_id':inverse.id,'expected_hash':inverse.action_hash}
    assert client.post(url,json=body).status_code==401
    assert client.post(url,json=body,headers=bearer(make_token(['viewer'],username='ap',sub='ap-sub'))).status_code==403
    headers=bearer(make_token(['approver'],username='ap',sub='ap-sub'))
    assert client.post(url,json={**body,'expected_hash':'0'*64},headers=headers).status_code==409
    assert calls==[]
    response=client.post(url,json=body,headers=headers)
    assert response.status_code==202 and calls[0]['expected_hash']==inverse.action_hash
    assert calls[0]['actor']['username']=='ap' and svc.approvals.get(inverse.id).status=='approved'
