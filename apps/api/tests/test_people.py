"""Who gets an account and what a person limited to a team can reach, checked at the routes."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import auth as auth_module, main, routes_people, teams
from app.approvals import ApprovalService
from app.clusters import CLUSTER_WIDE, EXTERNAL, ClusterError, KubeReader, Registry, check_document, namespace_directory, namespaces_of, visible_scopes
from app.config import settings
from app.deps import get_audit_service, get_documents
from app.local_auth import LocalAuth, LocalAuthError, MemoryUserStore, PostgresUserStore
from app.routes_clusters import get_incident_store, get_registry
from app.routes_ops import waiting_accounts

from .conftest import TEST_DB_URL
from .fakes import documents, problem, registry_for  # noqa: F401
from .helpers import bearer
from .test_clusters import config, incident_store  # noqa: F401

ADMIN, GOOD = "correct horse battery", "a long enough phrase 9"


@pytest.fixture
def world(backend, documents, tmp_path, monkeypatch, incident_store):  # noqa: F811
    service = LocalAuth(MemoryUserStore() if backend == "memory" else PostgresUserStore(TEST_DB_URL), "s" * 40)
    service.bootstrap("admin", ADMIN)
    monkeypatch.setattr(settings, "auth_mode", "local")
    monkeypatch.setattr(routes_people, "strangers", routes_people.Limiter(1000, 60))
    cfg = config(tmp_path).model_copy(update={"namespaces": ("shop", "pay"), "subjects": ("*",)})
    main.app.dependency_overrides |= {auth_module.get_local_auth: lambda: service, get_documents: lambda: documents, get_registry: lambda: registry_for(cfg), get_incident_store: lambda: incident_store}
    client = TestClient(main.app)

    def sign_in(name="admin", password=ADMIN): return bearer(client.post("/api/auth/login", json={"username": name, "password": password}).json()["access_token"])
    client.admin, client.sign_in, client.auth_service, client.cfg, client.documents, client.incidents = sign_in(), sign_in, service, cfg, documents, incident_store
    return client


def post(client, path, body=None, headers=None): return client.post(path, headers=headers or client.admin, json=body if body is not None else {})


def team(client, key="shop", scopes=None): return post(client, "/api/auth/teams", {"id": key, "name": key, "scopes": scopes or {"local": ["shop"]}})


def member(client, name="lan", role="approver", teams=("shop",)):
    client.auth_service.create(name, GOOD, role, teams=None if teams is None else list(teams), must_change=False)
    return client.sign_in(name, GOOD)


def test_signing_up_is_closed_until_an_administrator_opens_it(world):
    ask = {"username": "Lan", "password": GOOD, "note": "ops"}
    assert world.get("/api/auth/config").json()["registration"] is False
    assert post(world, "/api/auth/register", ask).json()["detail"]["code"] == "registration_closed"
    assert post(world, "/api/auth/registration", {"enabled": True}).status_code == 200 and world.get("/api/auth/config").json()["registration"] is True
    assert post(world, "/api/auth/register", ask).status_code == 202
    # A taken name gets the same answer, and the account behind it is untouched.
    assert post(world, "/api/auth/register", {"username": "admin", "password": GOOD}).json() == {"status": "received"} and world.sign_in()
    assert post(world, "/api/auth/register", {"username": "x", "password": "short"}).status_code == 422


def test_a_request_can_do_nothing_until_it_is_accepted(world):
    post(world, "/api/auth/registration", {"enabled": True}); post(world, "/api/auth/register", {"username": "lan", "password": GOOD}); team(world)
    login = lambda password=GOOD: world.post("/api/auth/login", json={"username": "lan", "password": password}).json()
    assert login()["detail"]["code"] == "account_pending" and login("wrong password")["detail"]["code"] == "invalid_credentials"
    assert post(world, "/api/auth/users/lan", {"role": "admin"}).json()["detail"]["code"] == "account_pending"
    assert post(world, "/api/auth/users/lan/accept", {"role": "operator"}).status_code == 422  # how much they see has to be said
    assert post(world, "/api/auth/users/lan/accept", {"role": "operator", "teams": ["nope"]}).json()["detail"]["code"] == "team_not_found"
    accepted = post(world, "/api/auth/users/lan/accept", {"role": "operator", "teams": ["shop"]}).json()
    assert accepted["status"] == "active" and accepted["teams"] == ["shop"]
    me = world.get("/api/me", headers=bearer(login()["access_token"])).json()
    assert me["role"] == "operator" and me["scopes"] == {"local": ["shop"]}
    assert post(world, "/api/auth/users/lan/accept", {"role": "admin", "teams": None}).status_code == 404 and post(world, "/api/auth/users/lan/reject").status_code == 404


def test_a_rejected_request_is_gone_and_real_accounts_cannot_be_rejected(world):
    world.auth_service.request("lan", GOOD)
    assert post(world, "/api/auth/users/lan/reject").status_code == 200 and world.auth_service.store.get("lan") is None
    assert post(world, "/api/auth/users/admin/reject").status_code == 404 and world.auth_service.store.get("admin")


def test_waiting_requests_are_limited(world, monkeypatch):
    monkeypatch.setattr("app.local_auth.MAX_PENDING", 1)
    world.auth_service.request("a1", GOOD)
    with pytest.raises(LocalAuthError, match="too_many_requests"): world.auth_service.request("a2", GOOD)
    monkeypatch.setattr(routes_people, "strangers", routes_people.Limiter(1, 60)); post(world, "/api/auth/registration", {"enabled": True})
    assert [post(world, "/api/auth/join", {"token": "t" * 30, "username": "x", "password": GOOD}).status_code for _ in range(2)] == [404, 429]


def test_an_invitation_works_once_and_carries_its_role_and_teams(world, monkeypatch):
    monkeypatch.setattr(settings, "panel_entry", "secretdoor"); team(world)
    made = post(world, "/api/auth/invites", {"role": "viewer", "teams": ["shop"]}).json(); path, token = made["path"].split("#")
    assert path == "/secretdoor/join" and token not in json.dumps(world.documents.list("invite")) and token not in world.get("/api/auth/invites", headers=world.admin).text
    join = lambda name, key=token, password=GOOD: post(world, "/api/auth/join", {"token": key, "username": name, "password": password})
    assert join("minh", password="short").status_code == 422 and join("admin").status_code == 409  # a mistake does not use it up
    assert join("minh").status_code == 201 and join("other").status_code == 404 and join("other", "x" * 40).status_code == 404
    row = world.auth_service.store.get("minh"); assert row["role"] == "viewer" and row["teams"] == ["shop"] and not row["must_change"]


def test_an_old_or_revoked_invitation_is_refused(world):
    made = post(world, "/api/auth/invites", {"role": "viewer", "teams": None}).json(); token = made["path"].split("#")[1]; key = routes_people.digest(token)
    world.documents.update("invite", key, lambda d: {**d, "until": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()})
    assert post(world, "/api/auth/join", {"token": token, "username": "x1", "password": GOOD}).json()["detail"]["code"] == "invite_invalid"
    assert post(world, f"/api/auth/invites/{made['id']}/delete").status_code == 200 and world.get("/api/auth/invites", headers=world.admin).json()["items"] == []


def test_only_administrators_manage_people(world):
    team(world); approver = member(world, "boss", "approver", None)
    for path, body in (("/api/auth/registration", {"enabled": True}), ("/api/auth/invites", {"role": "admin", "teams": None}), ("/api/auth/teams", {"id": "x", "name": "x", "scopes": {}}), ("/api/auth/teams/shop/delete", {}),
                       ("/api/auth/users/boss/accept", {"role": "admin", "teams": None}), ("/api/auth/users/boss/reject", {}), ("/api/auth/users/boss", {"teams": None})): assert post(world, path, body, approver).status_code == 403
    for path in ("/api/auth/invites", "/api/auth/teams"): assert world.get(path, headers=approver).status_code == 403


def test_someone_in_a_team_sees_only_its_namespaces(world):
    team(world); lan, free = member(world), member(world, "free", "approver", None)
    for namespace in ("shop", "pay"): world.incidents.record(problem(name=namespace + "-web", namespace=namespace))
    seen = lambda who: {i["namespace"] for i in world.get("/api/incidents", headers=who).json()["items"]}
    assert seen(lan) == {"shop"} and seen(free) == {"shop", "pay"}
    assert world.get("/api/clusters", headers=lan).json()["items"][0]["namespaces"] == ["shop"]
    hidden = next(i for i in world.get("/api/incidents", headers=free).json()["items"] if i["namespace"] == "pay")["id"]
    assert world.get(f"/api/incidents/{hidden}", headers=free).status_code == 200 and world.get(f"/api/incidents/{hidden}", headers=lan).status_code == 403
    for path in ("workloads?namespace=pay", "posture?namespace=pay", "investigate?namespace=pay&kind=Deployment&name=web"): assert world.get(f"/api/clusters/local/{path}", headers=lan).json()["detail"]["code"] == "namespace_forbidden"
    assert world.get("/api/audit", headers=lan).json()["detail"]["code"] == "needs_every_namespace" and world.get("/api/audit", headers=free).status_code == 200


def test_changing_a_team_applies_at_once_and_a_team_in_use_stays(world):
    team(world); lan = member(world)
    assert world.get("/api/clusters", headers=lan).json()["items"][0]["namespaces"] == ["shop"]
    team(world, scopes={"local": ["pay"]}); assert world.get("/api/clusters", headers=lan).json()["items"][0]["namespaces"] == ["pay"]
    assert post(world, "/api/auth/teams/shop/delete").json()["detail"]["code"] == "team_in_use"
    world.documents.delete(teams.KIND, "shop"); assert world.get("/api/clusters", headers=lan).json()["items"] == []  # a missing team opens nothing
    assert post(world, "/api/auth/users/lan", {"teams": []}).status_code == 200 and post(world, "/api/auth/teams/shop/delete").status_code == 404
    assert world.auth_service.store.get("lan")["teams"] == [] and post(world, "/api/auth/users/lan", {"disabled": False}).json()["teams"] == []


@pytest.mark.parametrize("body", [{"scopes": {"other": ["*"]}}, {"scopes": {"local": ["kube-system"]}}, {"scopes": {"local": []}}, {"scopes": {"local": ["*", "shop"]}}, {"id": "Bad Id", "scopes": {}}])
def test_teams_name_real_places(world, body): assert post(world, "/api/auth/teams", {"id": "t", "name": "t", **body}).status_code == 422


class Person:
    def __init__(self, scopes, role="approver"): self.scopes, self.role, self.sub = scopes, role, "local:x"


def test_limits_hold_in_the_cluster_reader_and_do_not_change_what_approvals_are_bound_to(tmp_path):
    cfg = config(tmp_path).model_copy(update={"namespaces": ("shop", "pay"), "subjects": ("*",)}); registry = type("R", (), {"clusters": {"local": cfg}, "get": Registry.get})()
    mine = registry.get("local", Person({"local": ["shop"]}))
    assert mine.allows("shop") and not mine.allows("pay") and namespaces_of(mine) == ("shop",) and mine.model_dump() == cfg.model_dump() and cfg.allows("pay")
    with pytest.raises(ClusterError, match="namespace_forbidden"): KubeReader(mine).namespace("pay")
    with pytest.raises(ClusterError, match="cluster_forbidden"): registry.get("local", Person({}))
    assert visible_scopes(registry, Person({"local": ["shop"]})) == {"local": {"shop"}} and {CLUSTER_WIDE, "pay"} < visible_scopes(registry, Person({"local": ["*"]}))["local"]
    assert EXTERNAL not in visible_scopes(registry, Person({"local": ["*"]})) and EXTERNAL in visible_scopes(registry, Person(None))
    namespace_directory.rows.clear()
    document = lambda namespace, cluster="local": {"binding": {"cluster_id": cluster} if cluster else {}, "actions": [{"namespace": namespace}]}
    check_document(registry, Person({"local": ["shop"]}), document("shop")); check_document(registry, Person(None), document("pay")); check_document(registry, Person(None), document("pay", None))
    for refused in (document("pay"), document("shop", None), {"binding": {"cluster_id": "local"}, "actions": []}):
        with pytest.raises(ClusterError, match="namespace_forbidden"): check_document(registry, Person({"local": ["shop"]}), refused)


def test_an_approver_cannot_decide_outside_the_team(world):
    from app.approvals import InMemoryApprovalStore
    from app.deps import get_approval_service
    from app.policy import Decision
    service = ApprovalService(InMemoryApprovalStore(), main.app.dependency_overrides[get_audit_service](), lambda _: Decision(True))
    main.app.dependency_overrides[get_approval_service] = lambda: service
    team(world); lan = member(world)
    make = lambda namespace: service.create(requested_by="other", role="operator", environment="dev", actions=[{"type": "rollout_restart", "kind": "Deployment", "namespace": namespace, "name": "web"}], binding={"cluster_id": "local"}).id
    mine, foreign = make("shop"), make("pay")
    assert [i["id"] for i in world.get("/api/approvals", headers=lan).json()["items"]] == [mine]
    for path in ("approve", "reject"): assert post(world, f"/api/approvals/{foreign}/{path}", {"reason": "no"} if path == "reject" else {}, lan).status_code == 403
    assert service.get(foreign).effective_status(datetime.now(timezone.utc)) == "pending" and post(world, f"/api/approvals/{mine}/approve", {}, lan).status_code == 200


def test_ending_sessions_and_last_sign_in(world):
    free = member(world, "free", "viewer", None)
    assert world.auth_service.store.get("free")["last_login_at"]
    assert post(world, "/api/auth/users/free", {}).status_code == 200 and world.get("/api/me", headers=free).status_code == 401


def test_problems_of_nodes_open_for_people_who_see_the_whole_cluster(world):
    """Seen in real use: every incident of a node answered 403, also to an administrator."""
    team(world); lan, free = member(world), member(world, "free", "viewer", None)
    row = problem(name="n1", namespace=CLUSTER_WIDE, signal="EarlyWarning"); row["workload"] = {"kind": "Node", "name": "n1"}; world.incidents.record(row)
    for path in ("", "/timeline", "/similar"):
        assert world.get(f"/api/incidents/{row['id']}{path}", headers=world.admin).status_code == 200, path
        assert world.get(f"/api/incidents/{row['id']}{path}", headers=free).status_code == 200, path
        assert world.get(f"/api/incidents/{row['id']}{path}", headers=lan).status_code == 403, path
    take = {"action": "acknowledge"}  # every button of the page goes through the same check
    assert post(world, f"/api/incidents/{row['id']}/lifecycle", take, lan).status_code == 403 and post(world, f"/api/incidents/{row['id']}/lifecycle", take).status_code == 200


def test_a_new_account_gets_a_place(world):
    team(world); new = {"username": "moi", "password": GOOD, "role": "viewer"}
    for path, body in (("/api/auth/users", new), ("/api/auth/invites", {"role": "viewer"})):
        assert post(world, path, {**body, "teams": []}).json()["detail"]["code"] == "team_required"
        assert post(world, path, {**body, "teams": ["shop"]}).status_code in (200, 201)


def test_an_invitation_says_at_once_that_it_cannot_be_used(world, monkeypatch):
    monkeypatch.setattr(routes_people, "visitors", routes_people.Limiter(3, 60)); team(world)
    token = post(world, "/api/auth/invites", {"role": "viewer", "teams": ["shop"]}).json()["path"].split("#")[1]; check = lambda key=token: world.post("/api/auth/join/check", json={"token": key})
    assert check().json() == {"state": "open"} and check("x" * 40).status_code == 404
    post(world, "/api/auth/join", {"token": token, "username": "minh", "password": GOOD})
    assert check().json()["detail"]["code"] == "invite_invalid" and check().status_code == 429


def test_only_people_who_exist_can_be_on_duty(world):
    member(world, "minh", "operator", None); member(world, "gone", "operator", None); post(world, "/api/auth/users/gone", {"disabled": True})
    week = {"id": "main", "name": "Main", "members": ["minh", "admin"], "start_date": "2026-11-02"}; save = lambda **change: post(world, "/api/oncall/schedules", {**week, **change})
    assert save().status_code == 200
    for name in ("khongco", "gone"):
        refused = save(members=["minh", name]).json()["detail"]; assert refused == {"code": "person_not_found", "reasons": [name]}
    swap = {"start": "2030-01-01T00:00:00Z", "end": "2030-01-02T00:00:00Z"}
    assert [post(world, "/api/oncall/schedules/main/overrides", {"username": n, **swap}).status_code for n in ("khongco", "minh")] == [422, 200]
    step = lambda name: post(world, "/api/oncall/policy", {"enabled": True, "steps": [{"after_minutes": 0, "kind": "user", "target": name}]}).status_code
    assert step("khongco") == 422 and step("minh") == 200
    assert world.get("/api/oncall", headers=world.admin).json()["accounts"] == ["admin", "minh"]
    assert world.get("/api/oncall", headers=member(world, "xem", "viewer", None)).json()["accounts"] is None


def test_the_overview_shows_an_administrator_who_waits_for_an_account(world):
    post(world, "/api/auth/registration", {"enabled": True}); world.post("/api/auth/register", json={"username": "tuan", "password": GOOD})
    ask = lambda role: waiting_accounts(SimpleNamespace(app=main.app), SimpleNamespace(role=role))
    assert ask("admin") == 1 and ask("approver") is None
    post(world, "/api/auth/users/tuan/reject"); assert ask("admin") == 0


def test_the_menu_knows_who_may_see_what_belongs_to_no_cluster(world):
    team(world)
    def everywhere(headers): return world.get("/api/me", headers=headers).json()["everywhere"]
    assert everywhere(world.admin) is True and everywhere(member(world, "free", teams=None)) is True
    lan = member(world); assert everywhere(lan) is False and world.get("/api/aws", headers=lan).json()["detail"]["code"] == "aws_needs_every_cluster"
