from fastapi.testclient import TestClient
from app.main import app
from .helpers import bearer,make_token


def test_integration_status_is_admin_only_and_explicitly_disabled():
    client=TestClient(app)
    assert client.get('/api/integrations/status').status_code==401
    assert client.get('/api/integrations/status',headers=bearer(make_token(['viewer']))).status_code==403
    response=client.get('/api/integrations/status',headers=bearer(make_token(['admin'])))
    assert response.status_code==200
    data=response.json()
    assert data['gitops']['pr_execution_enabled'] is False
    assert data['on_call']=={'voice_enabled':False,'escalation_enabled':False}
