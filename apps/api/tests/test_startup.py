"""The API must recover on its own when it starts before the database."""
import threading
import time

from fastapi.testclient import TestClient

from app import main


def test_the_first_administrator_is_created_once_the_database_answers(monkeypatch):
    calls, ready = [], threading.Event()

    def prepare():
        calls.append(1)
        if len(calls) < 3: raise ConnectionError("database is still starting")
        ready.set()
    monkeypatch.setattr(main, "prepare_database", prepare)
    retry = main.prepare_when_ready
    monkeypatch.setattr(main, "prepare_when_ready", lambda stop: retry(stop, pause=0.01))
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200  # the API answers meanwhile
        assert ready.wait(5)
        time.sleep(0.05)
        assert len(calls) == 3  # and it stops trying after success


def test_retries_end_with_the_process(monkeypatch):
    monkeypatch.setattr(main, "prepare_database", lambda: (_ for _ in ()).throw(ConnectionError()))
    stop = threading.Event()
    worker = threading.Thread(target=main.prepare_when_ready, args=(stop, 0.01))
    worker.start(); stop.set(); worker.join(2)
    assert not worker.is_alive()


def test_preparing_creates_the_configured_administrator(monkeypatch):
    seen = []
    monkeypatch.setattr(main.db, "ensure_schema", lambda url: seen.append("schema"))
    monkeypatch.setattr(main, "_local_auth", lambda: type("Auth", (), {"bootstrap": lambda self, name, password: seen.append(name)})())
    monkeypatch.setattr(main.settings, "auth_mode", "local")
    main.prepare_database()
    assert seen == ["schema", main.settings.local_admin_username]
    monkeypatch.setattr(main.settings, "auth_mode", "oidc")
    main.prepare_database()
    assert seen[2:] == ["schema"]
