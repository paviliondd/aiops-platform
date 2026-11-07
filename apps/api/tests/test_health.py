from fastapi.testclient import TestClient

from app import main

client = TestClient(main.app)


def test_health_returns_200():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_ready_ok_when_dependencies_up(monkeypatch):
    monkeypatch.setattr(main, "_check_postgres", lambda: True)
    monkeypatch.setattr(main, "_check_redis", lambda: True)
    monkeypatch.setattr(main, "_check_opa", lambda: True)
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json()["status"] == "ready"


def test_ready_503_when_dependency_down(monkeypatch):
    monkeypatch.setattr(main, "_check_postgres", lambda: False)
    monkeypatch.setattr(main, "_check_redis", lambda: True)
    monkeypatch.setattr(main, "_check_opa", lambda: True)
    r = client.get("/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["postgres"] is False
