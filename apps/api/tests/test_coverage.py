"""What is not read is said to be unread, with the smallest permission that would change it."""
import json
from datetime import timedelta

import pytest
from app import coverage, foresight, resources
from app.clusters import ClusterError
from app.config import settings
from app.incidents import MemoryIncidentStore
from app.inventory import KIND, snapshot

from .fakes import NOW, api, auth, cluster, documents, telemetry, used


def state(items): return {i["what"]: (i["state"], i["reason"]) for i in items}


def store(documents, cluster, at=NOW, **known):
    documents.put(KIND, "local/shop", snapshot(cluster, "shop", at) | {"at": at.isoformat()})
    documents.put(resources.KIND, "local", {"at": at.isoformat(), "nodes": [], "coverage": {"nodes": "available", "stats": "available", "volumes": "available", "quotas": "available", "jobs": "available", **known}})
    documents.put(foresight.KIND, "local", {"at": at.isoformat(), "items": [], "coverage": {"certificates": "not_installed"}})


def test_a_refused_source_is_a_gap_with_its_rule_and_an_absent_one_is_only_off(cluster, documents, monkeypatch):
    def optional(ns, what):
        raise ClusterError("kubernetes_request_denied" if what == "horizontalpodautoscalers" or "scaler" in what else "kubernetes_unavailable", 502, missing="scaler" not in what)
    cluster.optional = optional
    store(documents, cluster)
    items = coverage.of_cluster("local", {"shop"}, documents, NOW)
    seen = state(items)
    assert seen["workloads"] == ("read", None) and seen["nodes"] == ("read", None)
    assert seen["autoscalers"] == ("gap", "kubernetes_request_denied") and seen["certificates"] == ("off", "not_installed") and seen["prometheus"] == ("off", "prometheus_not_configured")
    rule = next(i["rule"] for i in items if i["what"] == "autoscalers")
    assert rule == {"apiGroups": ["autoscaling"], "resources": ["horizontalpodautoscalers"], "verbs": ["list"], "scope": "namespace"}
    assert all(i["rule"] is None for i in items if i["reason"] != "kubernetes_request_denied")


def test_old_and_missing_answers_are_never_fine(cluster, documents):
    assert state(coverage.of_cluster("local", {"shop"}, documents, NOW))["workloads"] == ("gap", "not_read")
    store(documents, cluster)
    later = state(coverage.of_cluster("local", {"shop"}, documents, NOW + timedelta(hours=2)))
    assert later["workloads"] == ("gap", "stale") and later["nodes"] == ("gap", "stale") and later["certificates"] == ("gap", "not_read")


def test_one_unread_namespace_makes_the_source_partial(cluster, documents):
    store(documents, cluster)
    found = next(i for i in coverage.of_cluster("local", {"shop", "pay"}, documents, NOW) if i["what"] == "workloads")
    assert (found["state"], found["reason"], found["namespaces"], found["namespace_total"]) == ("partial", "not_read", ["pay"], 2)


def test_the_page_shows_gaps_first_and_platform_sources_only_to_people_who_see_every_cluster(cluster, monkeypatch):
    monkeypatch.setattr(settings, "aws_accounts", json.dumps([{"id": "prod", "account_id": "111122223333", "regions": ["ap-southeast-1"], "role_arn": "arn:aws:iam::111122223333:role/r"}]))
    client = api(cluster.cfg, MemoryIncidentStore())
    assert client.get("/api/coverage").status_code == 401
    found = client.get("/api/coverage", headers=auth("admin")).json()
    order = [coverage.ORDER[i["state"]] for i in found["items"]]
    assert order == sorted(order) and sum(found["counts"].values()) == len(order)
    assert {i["what"] for i in found["items"]} >= {"workloads", "logs", "log_sources", "traces", "aws"}
    used("get_documents").put("aws", "prod", {"at": NOW.isoformat(), "coverage": {"ap-southeast-1/databases": "aws_access_denied", "ap-southeast-1/alarms": "available"}})
    cloud = next(i for i in client.get("/api/coverage", headers=auth("admin")).json()["items"] if i["what"] == "aws")
    assert (cloud["state"], cloud["reason"], cloud["facts"]) == ("partial", "aws_access_denied", {"account": "prod", "parts": "ap-southeast-1/databases"})


def test_a_viewer_of_one_cluster_sees_neither_other_clusters_nor_the_platform(cluster):
    hidden = cluster.cfg.model_copy(update={"id": "hidden", "subjects": ["someone-else"]})
    assert api(hidden, MemoryIncidentStore()).get("/api/coverage", headers=auth("viewer")).json()["items"] == []
