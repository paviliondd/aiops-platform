"""One database stops, five services fail: that is one problem."""
from datetime import datetime, timedelta, timezone

import pytest

from app import correlate, inventory, viewpoints
from app.incidents import IncidentService, MemoryIncidentStore, ground, new_incident
from app.incident_history import conclusion
from app.lifecycle import resolve
from app.noise import Suppressor
from app.audit import AuditService, InMemoryAuditStore
from app.documents import MemoryDocuments

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)


def failed(name, log="", minute=0, signals=("CrashLoopBackOff",), kind="Deployment", namespace="shop"):
    return new_incident(fingerprint=f"{namespace}/{name}", cluster_id="c", namespace=namespace, pod=f"{name}-x", workload=(kind, name), found=list(signals),
                        evidence={"logs": {"app": log}, "events": []}, at=(NOW + timedelta(minutes=minute)).isoformat())


def place(namespace="shop", calls=None, nodes=None, ip=None):
    names = ("orders-db", "orders", "checkout", "web", "cache")
    return {"cluster_id": "c", "namespace": namespace, "at": NOW.isoformat(), "coverage": {}, "ingresses": [],
            "services": [{"name": n, "type": "ClusterIP", "ip": ip if n == "orders-db" else None, "ports": [80], "targets": [f"Deployment/{n}"]} for n in names],
            "workloads": [{"kind": "Deployment", "name": n, "replicas": 1, "ready": 0, "images": {}, "resources": {}, "gitops": [], "labels": {}, "calls": (calls or {}).get(n, []), "revision": None, "changed_by": None, "chart": None, "pods": [{"name": f"{n}-x", "phase": "Running", "ready": False, "restarts": 3, "node": (nodes or {}).get(n)}]} for n in names]}


REFUSED = "ERROR could not connect to orders-db:5432: connection refused"


def test_services_that_name_the_database_follow_from_it():
    db, a, b = failed("orders-db", "boom", 1), failed("orders", REFUSED), failed("checkout", REFUSED, 2)
    found = correlate.related([db, a, b], [place()])
    assert found[a["id"]]["origin"]["name"] == "orders-db" and found[a["id"]]["origin"]["how"] == "error"
    assert sorted(x["name"] for x in found[db["id"]]["affected"]) == ["checkout", "orders"]


def test_address_of_a_service_counts_as_its_name():
    db, a = failed("orders-db"), failed("orders", "dial tcp 10.96.4.4:5432: connect: connection refused")
    assert correlate.roots([db, a], [place(ip="10.96.4.4")])[a["id"]]["origin"] == db["id"]


def test_chain_leads_to_the_first_cause():
    db, a, w = failed("orders-db"), failed("orders", REFUSED), failed("web", "Error: something", 3)
    found = correlate.roots([db, a, w], [place(calls={"web": ["shop/orders"]})])
    assert found[w["id"]] == {"origin": db["id"], "how": "settings", "via": "orders"}


def test_own_problem_is_never_blamed_on_a_neighbour():
    db, a = failed("orders-db"), failed("orders", signals=("OOMKilled",))
    assert correlate.roots([db, a], [place(calls={"orders": ["shop/orders-db"]})]) == {}


def test_same_moment_alone_joins_nothing():
    assert correlate.roots([failed("orders-db"), failed("cache"), failed("web")], [place()]) == {}


def test_a_later_failure_is_not_the_origin():
    db, a = failed("orders-db", minute=45), failed("orders", REFUSED)
    assert correlate.roots([db, a], [place()]) == {}


def test_two_that_call_each_other_end_somewhere():
    a, b = failed("orders", "x", 0), failed("checkout", "x", 1)
    assert correlate.roots([b, a], [place(calls={"orders": ["shop/checkout"], "checkout": ["shop/orders"]})]) == {b["id"]: {"origin": a["id"], "how": "settings", "via": "orders"}}


def test_pods_of_a_broken_node_follow_from_the_node():
    node, a, own = failed("n1", signals=("EarlyWarning",), kind="Node", namespace="(cluster)"), failed("orders", "x", 1), failed("web", "x", 1)
    assert correlate.roots([node, a, own], [place(nodes={"orders": "n1", "web": "n2"})]) == {a["id"]: {"origin": node["id"], "how": "node", "via": "n1"}}


@pytest.mark.parametrize("check, follows", [("node_disk", ["disk"]), ("node_down", ["disk", "refused"])])
def test_a_node_that_only_runs_low_is_not_why_a_program_cannot_connect(check, follows):
    """Seen in real use: a refused connection was explained by a disk that was 85% full, and its message was held back."""
    node = new_incident(fingerprint="node", cluster_id="c", namespace="(cluster)", pod="n1", workload=("Node", "n1"), found=["EarlyWarning"], evidence={"alert": {"name": check, "summary": "x"}}, at=NOW.isoformat())
    rows = {"disk": failed("orders", "write /data/x: no space left on device", 1), "refused": failed("web", "ERROR could not connect to elsewhere:5432: connection refused", 1)}
    found = correlate.roots([node, *rows.values()], [place(nodes={"orders": "n1", "web": "n1"})])
    assert sorted(name for name, row in rows.items() if row["id"] in found) == follows


def test_settings_reveal_names_but_never_values():
    template = {"spec": {"containers": [{"name": "a", "args": ["--upstream=http://cache.shop.svc.cluster.local:6379"], "env": [
        {"name": "DATABASE_URL", "value": "postgres://app:hunter2secret@orders-db:5432/x"}, {"name": "CACHE_HOST", "value": "cache"},
        {"name": "MODE", "value": "web"}, {"name": "KEY", "valueFrom": {"secretKeyRef": {"name": "k", "key": "k"}}}]}]}}
    hosts = inventory.called_hosts(template)
    assert hosts == ["cache", "cache.shop.svc.cluster.local", "orders-db"] and "hunter2" not in str(hosts)
    assert inventory.service_called("orders-db", "shop", {"orders-db"}) == "shop/orders-db" and inventory.service_called("api.github.com", "shop", {"api"}) is None
    assert inventory.service_called("cache.other.svc.cluster.local", "shop", set()) == "other/cache" and inventory.service_called("mode", "shop", {"web"}) is None


@pytest.fixture
def world():
    documents, store = MemoryDocuments(), MemoryIncidentStore()
    documents.put("inventory", "c/shop", place(calls={"orders": ["shop/orders-db"], "checkout": ["shop/orders-db"]}))
    return documents, store


class Phone:
    enabled, outbox_enabled = True, False
    def __init__(self, suppressor): self.suppressor, self.sent = suppressor, []
    def send(self, row):
        if self.suppressor.check(row, row.get("event", "detected")): return []
        self.sent.append(row["workload"]["name"]); return []


def test_one_message_per_problem_and_the_rest_speak_up_if_they_stay_broken(world):
    documents, store = world
    phone = Phone(Suppressor(documents, origin_of=correlate.origin_finder(store, documents)))
    service = IncidentService(store, AuditService(InMemoryAuditStore()), phone)
    db, _ = service.save(failed("orders-db"), "t")
    row, _ = service.save(failed("orders", REFUSED, 1), "t")
    service.save(failed("web", signals=("OOMKilled",)), "t")
    assert phone.sent == ["orders-db", "web"] and store.get(row["id"])["follows"] == db["id"]
    end = NOW + timedelta(minutes=5)
    store.mutate(db["id"], lambda d: resolve(d, "me", "restarted", end))
    service.tick(end + timedelta(minutes=2)); assert phone.sent == ["orders-db", "web"]
    service.tick(end + timedelta(minutes=6)); assert phone.sent == ["orders-db", "web", "orders"]
    service.tick(end + timedelta(minutes=7)); assert phone.sent.count("orders") == 1


def test_people_can_turn_grouping_off_and_an_error_never_silences(world):
    documents, store = world
    store.record(failed("orders-db"))
    finder, late = correlate.origin_finder(store, documents), failed("orders", REFUSED, 1)
    assert Suppressor(documents, origin_of=finder).check(late, "detected") == "part_of_incident"
    documents.put("settings", "fatigue", {"group": False})
    assert Suppressor(documents, origin_of=finder).check(late, "detected") is None
    documents.put("settings", "fatigue", {})
    assert Suppressor(documents, origin_of=lambda row: 1 / 0).check(late, "detected") is None


def test_most_used_workload_is_looked_at_first(world):
    count = correlate.callers(world[0])
    assert (count("c", "shop", "Deployment/orders-db"), count("c", "shop", "Deployment/orders"), count("c", "gone", "Deployment/x")) == (2, 0, 0)


def test_conclusion_without_evidence_is_rejected_and_cannot_act():
    plan = {"confidence": .9, "actions": [{"type": "scale"}], "evidence": [{"source": "logs", "quote": "made up line"}]}
    good = {"confidence": .9, "actions": [{"type": "scale"}], "evidence": [{"source": "logs", "quote": "connection refused"}]}
    evidence = {"logs": {"app": REFUSED}}
    bad = ground(plan, evidence)
    assert bad["rejected"] and bad["actions"] == [] and ground({"confidence": .9, "actions": [], "evidence": []}, evidence)["rejected"]
    fine = ground(good, evidence)
    assert "rejected" not in fine and len(fine["actions"]) == 1


def test_dropped_conclusion_is_not_repeated_elsewhere():
    assert conclusion({"plan": {"root_cause": "x", "rejected": True}}) is None and conclusion({"plan": {"root_cause": "x"}}) == {"root_cause": "x"} and conclusion({}) is None


def test_five_looks_and_the_stage():
    db, a = failed("orders-db"), failed("orders", REFUSED, 1)
    links = correlate.related([db, a], [place()])
    found = {look["look"]: look for look in viewpoints.looks(a, [], [place()], links[a["id"]], [])}
    assert tuple(found) == viewpoints.LOOKS and found["dependencies"]["name"] == "orders-db" and found["logs"]["result"] == "suspect"
    assert found["metrics"]["result"] == "no_data" and found["changes"]["result"] == "clear"
    assert viewpoints.stage(a) == "resolve" and viewpoints.stage(failed("web")) == "analyze"
    assert viewpoints.stage(a, {"state": "watching"}) == "validate" and viewpoints.stage({**a, "status": "resolved"}) == "done"


def test_stored_readings_count_when_the_evidence_has_none():
    row = failed("web")
    def metrics(**used): return viewpoints.looks(row, [], [], None, [], [{"pod": "web-1", "memory_max": 50, "memory_limit": 100, "cpu_max": .1, "cpu_limit": 1.0, **used}])[0]
    assert metrics()["fact"] == "within_limits" and metrics(memory_max=95)["fact"] == "pod_memory_near_limit" and metrics(memory_max=95)["percent"] == 95
    assert metrics(cpu_max=.97)["fact"] == "pod_cpu_near_limit" and metrics(memory_limit=None, cpu_limit=None)["result"] == "clear"
