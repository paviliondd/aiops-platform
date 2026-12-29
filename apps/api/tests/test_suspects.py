"""A change is ranked by how it relates to the failing workload, not only by when it happened."""
from datetime import datetime, timedelta, timezone

from app import suspects
from app.correlate import Map
from app.telemetry import MemoryTelemetry

T = datetime(2026, 12, 28, 10, tzinfo=timezone.utc)


def change(workload, minutes, what="image", namespace="shop", **more):
    return {"id": f"{workload}-{minutes}", "cluster_id": "c", "namespace": namespace, "workload": workload, "change": what, "at": T - timedelta(minutes=minutes), "by": None, "details": [], **more}


def incident(rule="crash-generic", line="", **more):
    return {"id": "i", "cluster_id": "c", "namespace": "shop", "workload": {"kind": "Deployment", "name": "web"}, "first_seen": T.isoformat(),
            "diagnosis": {"findings": [{"rule": rule, "facts": {"log_line": line}}]}, **more}


def place(namespace="shop", services=(), workloads=()):
    return {"cluster_id": "c", "namespace": namespace, "services": [{"name": n, "ip": None, "targets": [t]} for n, t in services], "workloads": list(workloads)}


WEB = {"kind": "Deployment", "name": "web", "calls": ["data/orders-db"], "configs": ["web-config"], "pods": []}
PLACES = Map([place(workloads=[WEB]), place("data", [("orders-db", "StatefulSet/orders-db")])])


def ranked(*changes, row=None, origin=None):
    return [(c["workload"], c["relation"], c["confidence"]) for c in suspects.rank(row or incident(), changes, PLACES, origin)]


def test_the_workloads_own_change_comes_before_a_newer_one_next_to_it():
    assert ranked(change("Deployment/other", 2, "scaled"), change("Deployment/new", 4, "created"), change("Deployment/web", 6)) == [
        ("Deployment/web", "same", "likely"), ("Deployment/other", "nearby", "weak"), ("Deployment/new", "nearby", "weak")]


def test_two_equally_good_explanations_are_both_only_possible():
    found = ranked(change("Deployment/web", 5), change("ConfigMap/web-config", 4, "config"))
    assert {c[1:] for c in found} == {("same", "possible"), ("config", "possible")}


def test_a_configmap_counts_only_when_the_workload_reads_it():
    assert ranked(change("ConfigMap/web-config", 5, "config"), change("ConfigMap/unused", 1, "config")) == [
        ("ConfigMap/web-config", "config", "likely"), ("ConfigMap/unused", "nearby", "weak")]


def test_a_change_of_something_it_calls_in_another_namespace():
    found = suspects.rank(incident(), [change("StatefulSet/orders-db", 3, namespace="data")], PLACES)
    assert (found[0]["relation"], found[0]["via"], found[0]["confidence"]) == ("dependency", "orders-db", "likely")
    # A workload with that name somewhere else is not what the service points at.
    assert ranked(change("StatefulSet/orders-db", 3))[0][1:] == ("nearby", "weak")


def test_the_incident_it_follows_from_points_at_the_change():
    assert ranked(change("Deployment/auth", 3), origin={"namespace": "shop", "workload": "Deployment/auth"}) == [("Deployment/auth", "origin", "likely")]


def test_the_autoscaler_is_not_a_suspect_and_an_unreadable_one_counts_less():
    assert ranked(change("Deployment/web", 3, "scaled", automatic=True)) == []
    known, unsure = (suspects.rank(incident(), [change("Deployment/web", 3, "scaled", **m)], PLACES)[0]["score"] for m in ({}, {"automatic": None}))
    assert unsure < known


def test_only_the_two_hours_before_and_the_minute_after():
    found = suspects.rank(incident(), [change("Deployment/web", m) for m in (-30, -1, 3, 50, 300)], PLACES)
    assert [c["minutes_before"] for c in found] == [-1, 3, 50]


def test_changes_of_a_namespace_the_reader_may_not_see_are_left_out():
    telemetry = MemoryTelemetry(); telemetry.add_changes([change("Deployment/web", 9), change("StatefulSet/orders-db", 3, namespace="data")])
    snapshots = [place(workloads=[WEB]), place("data", [("orders-db", "StatefulSet/orders-db")])]
    def seen(*namespaces): return {c["namespace"] for c in suspects.of_incident(incident(), {"c": set(namespaces)}, telemetry, snapshots)}
    assert seen("shop") == {"shop"} and seen("shop", "data") == {"shop", "data"}


def test_the_model_gets_names_and_no_values():
    found = suspects.rank(incident(), [change("Deployment/web", 3, details=[{"field": "image", "before": "a", "after": "b"}]), change("Deployment/other", 1)], PLACES)
    assert suspects.for_model(found) == [{"workload": "Deployment/web", "namespace": "shop", "change": "image", "minutes_before": 3, "relation": "same", "confidence": "likely"}]
    assert suspects.for_model(None) == []
