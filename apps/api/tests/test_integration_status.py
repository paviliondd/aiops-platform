from fastapi.testclient import TestClient
from app import deps
from app.llm import InMemoryUsageStore, LLMGateway
from app.main import app
from .helpers import bearer,make_token


def test_integration_status_is_admin_only_and_explicitly_disabled():
    app.dependency_overrides[deps.get_llm_gateway] = lambda: LLMGateway([], InMemoryUsageStore())
    client=TestClient(app)
    assert client.get('/api/integrations/status').status_code==401
    assert client.get('/api/integrations/status',headers=bearer(make_token(['viewer']))).status_code==403
    response=client.get('/api/integrations/status',headers=bearer(make_token(['admin'])))
    assert response.status_code==200
    data=response.json()
    assert data['gitops']['pr_execution_enabled'] is False
    assert data['on_call']=={'voice_enabled':False,'escalation_enabled':False}


def test_gitops_status_requires_all_configuration_and_never_returns_token(monkeypatch):
    import json
    from app.config import settings
    from .test_gitops import TARGET
    app.dependency_overrides[deps.get_llm_gateway] = lambda: LLMGateway([], InMemoryUsageStore())
    client=TestClient(app)
    monkeypatch.setattr(settings,'gitops_repository','owner/repo')
    monkeypatch.setattr(settings,'public_url','https://aiops.example')
    monkeypatch.setattr(settings,'gitops_targets',json.dumps([TARGET]))
    monkeypatch.setenv('GITHUB_APP_TOKEN','private-value-not-for-response')
    response=client.get('/api/integrations/status',headers=bearer(make_token(['admin'])))
    assert response.json()['gitops']['pr_execution_enabled'] is True
    assert 'private-value' not in response.text
    monkeypatch.setattr(settings,'gitops_targets','[]')
    assert client.get('/api/integrations/status',headers=bearer(make_token(['admin']))).json()['gitops']['pr_execution_enabled'] is False
