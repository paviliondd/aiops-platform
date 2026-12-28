"""The four stages as the pages read them."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import inventory, main
from app.deps import get_audit_service, get_documents
from app.execution import ExecutionService
from app.lifecycle import resolve
from app.routes_clusters import get_incident_store, get_registry
from app.routes_execution import get_execution_service
from app.incidents import MemoryIncidentStore, PostgresIncidentStore

from .conftest import TEST_DB_URL
from .helpers import bearer, make_token
from .test_correlate import REFUSED, failed, place
from .test_execution import ACTION, AP, CURRENT, OP, FakeReader, FakeSandbox, execution_store, svc  # noqa: F401
from .test_recovery import live  # noqa: F401


def shop(name, log="", minute=0, **extra):
    return {**failed(name, log, minute, **extra), "cluster_id": "local"}


def given(value): return lambda: value


def auth(role="viewer", name="ap"): return bearer(make_token([role], username=name, sub=f"{name}-sub"))


@pytest.fixture
def world(live, backend):  # noqa: F811
    store = MemoryIncidentStore() if backend == "memory" else PostgresIncidentStore(TEST_DB_URL)
    documents = main.app.dependency_overrides.get(get_documents, get_documents)()
    documents.put(inventory.KIND, "local/shop", {**place(calls={"orders": ["shop/orders-db"]}), "cluster_id": "local"})
    live.incidents = store
    for dependency, value in ((get_incident_store, store), (get_registry, live.registry), (get_execution_service, live), (get_audit_service, live.audit), (get_documents, documents)):
        main.app.dependency_overrides[dependency] = given(value)
    yield SimpleNamespace(client=TestClient(main.app), store=store, service=live)
    main.app.dependency_overrides.clear()


def test_story_shows_origin_looks_and_no_change(world):
    db, row = world.store.record(shop("orders-db", "boom"))[0], world.store.record(shop("orders", REFUSED, 1))[0]
    story = world.client.get(f"/api/incidents/{row['id']}/story", headers=auth()).json()
    assert story["related"]["origin"]["id"] == db["id"] and story["stage"] == "resolve" and story["change"] is None and story["lesson_draft"] is None
    assert [look["look"] for look in story["looks"]] == ["metrics", "logs", "state", "changes", "dependencies"]
    board = world.client.get("/api/incident-board", headers=auth()).json()
    assert board["problems"] == 1 and [a["id"] for a in board["related"][db["id"]]["affected"]] == [row["id"]] and sum(board["counts"].values()) == 1


def test_overview_counts_problems_and_not_alerts(world):
    db, _ = world.store.record(shop("orders-db", "boom"))[0], world.store.record(shop("orders", REFUSED, 1))[0]
    seen = world.client.get("/api/overview", headers=auth()).json()["incidents"]
    assert seen["active"] == 2 and seen["problems"] == 1 and [i["id"] for i in seen["items"]] == [db["id"]] and seen["items"][0]["affected"][0]["name"] == "orders"


def test_strangers_and_visitors_see_nothing(world):
    row = world.store.record(shop("orders", REFUSED))[0]
    assert world.client.get(f"/api/incidents/{row['id']}/story").status_code == 401 and world.client.get("/api/incident-board").status_code == 401
    assert world.client.get(f"/api/incidents/{row['id']}/story", headers=auth(name="outsider")).status_code in (403, 404)
    assert world.client.get("/api/incident-board", headers=auth(name="outsider")).json()["stages"] == {}


def test_change_moves_the_incident_to_validate_and_then_drafts_a_lesson(world):
    now, service = datetime.now(timezone.utc), world.service
    row = {**shop("web", signals=("OOMKilled",)), "opened_at": (now - timedelta(minutes=5)).isoformat()}
    row["evidence"]["owner"] = {"status": "available", "workload": {"kind": "Deployment", "name": "web", "uid": "uid-web"}}
    row = world.store.record(row)[0]
    asked = world.client.post("/api/clusters/local/proposals", headers=auth("operator", "op"), json={"action": ACTION, "incident_id": row["id"], "auto_rollback": True})
    assert asked.status_code == 201 and asked.json()["binding"]["rollback"]["action"]["replicas"] == 1
    read = lambda: world.client.get(f"/api/incidents/{row['id']}/story", headers=auth()).json()  # noqa: E731
    assert read()["change"]["state"] == "pending" and read()["stage"] != "validate"
    a = service.approvals.get(asked.json()["id"])
    service.approvals.approve(a.id, user=AP.username, role=AP.role); service.execute(a.id, a.action_hash, AP)
    assert read()["change"]["state"] == "watching" and read()["stage"] == "validate" and read()["change"]["auto_rollback"]
    world.store.mutate(row["id"], lambda d: {**d, "observation": {**d["observation"], "state": "not_observed"}})
    from app import executor
    for minute in range(1, 12): executor.verify_due(service, now + timedelta(minutes=minute, seconds=5))
    story = read()
    assert story["change"]["state"] == "healthy" and story["lesson_draft"]["action"]["replicas"] == 2 and story["lesson_draft"]["source"] == "rules"
    assert [e["kind"] for e in world.store.get(row["id"])["timeline"]][-1] == "recovery_healthy"


def test_restart_cannot_promise_an_undo_over_the_api(world):
    answer = world.client.post("/api/clusters/local/proposals", headers=auth("operator", "op"), json={"action": {**{k: ACTION[k] for k in ("kind", "namespace", "name")}, "type": "rollout_restart"}, "auto_rollback": True})
    assert answer.status_code == 422 and answer.json()["detail"]["code"] == "no_exact_inverse"
