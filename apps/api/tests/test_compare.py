"""A pod that differs from its twins, and a version that needs more than the one before it."""
from datetime import timedelta

import pytest
from app import compare, foresight
from app.inventory import snapshot
from app.logscan import MemoryLogStore, PostgresLogStore
from app.telemetry import SIZES
from app.watcher import prune

from .conftest import TEST_DB_URL
from .fakes import NOW, cluster, deployment, documents, telemetry

MB, STEP = 2**20, timedelta(minutes=5)


def use(telemetry, pod, start, steps, cpu, memory, workload="Deployment/web"):
    """What the collector writes: one record per pod, and one per hour that is kept much longer."""
    for i in range(steps):
        row = {"cluster_id": "local", "namespace": "shop", "workload": workload, "cpu": cpu, "memory": memory * MB}
        telemetry.add_pod_usage(start + i * STEP, [{**row, "pod": pod, **dict.fromkeys(SIZES)}]); telemetry.add_usage(start + i * STEP, [{**row, "container": "app"}])


def inventory(pods=("a", "b", "c"), kind="Deployment"):
    return [{"cluster_id": "local", "namespace": "shop", "workloads": [{"kind": kind, "name": "web", "pods": [{"name": p, "ready": True} for p in pods]}]}]


def released(telemetry, hours=3, what="image"):
    at = NOW - timedelta(hours=hours)
    telemetry.add_changes([{"id": "c1", "cluster_id": "local", "namespace": "shop", "workload": "Deployment/web", "change": what, "at": at, "by": None, "details": []}])
    return at


def found(telemetry, kind="Deployment", logs=None): return [(f["check"], f["target"], f["facts"].get("metric")) for f in compare.scan("local", inventory(kind=kind), telemetry, logs, NOW)]


def test_only_a_pod_that_differs_the_whole_time_is_reported(telemetry):
    start = NOW - timedelta(minutes=50)
    for pod in ("a", "b"): use(telemetry, pod, start, 10, 0.05, 200)
    use(telemetry, "c", start, 10, 0.05, 900)
    assert found(telemetry) == [("pod_differs", "c", "memory")]
    assert found(telemetry, kind="StatefulSet") == []
    facts = compare.scan("local", inventory(), telemetry, None, NOW)[0]["facts"]
    assert facts["workload"] == "Deployment/web" and facts["twins"] == 2 and facts["own"] != facts["usual"]


@pytest.mark.parametrize("cpu,memory,steps", [(0.02, 10, 10), (0.05, 330, 10), (0.05, 900, 3)])
def test_small_mild_or_short_differences_are_ignored(telemetry, cpu, memory, steps):
    start = NOW - timedelta(minutes=50)
    for pod in ("a", "b"): use(telemetry, pod, start, 10, 0.005, 2 if memory == 10 else 200)
    use(telemetry, "c", start, steps, cpu, memory)
    assert found(telemetry) == []


def test_a_heavier_version_is_reported_with_both_numbers(telemetry):
    at = released(telemetry)
    use(telemetry, "old", at - timedelta(hours=3), 35, 0.1, 300); use(telemetry, "new", at + timedelta(minutes=5), 34, 0.1, 600)
    assert found(telemetry) == [("release_heavier", "Deployment/web", "memory")]
    assert compare.scan("local", inventory(), telemetry, None, NOW)[0]["facts"]["percent"] == 100


def test_the_same_load_as_yesterday_is_not_blamed_on_the_version(telemetry):
    at = released(telemetry)
    use(telemetry, "old", at - timedelta(hours=3), 35, 0.1, 300); use(telemetry, "old", at - timedelta(days=1), 36, 0.1, 600); use(telemetry, "new", at + timedelta(minutes=5), 34, 0.1, 600)
    assert found(telemetry) == []


@pytest.mark.parametrize("last_week,expected", [(0.4, []), (0.1, [("release_heavier", "Deployment/web", "cpu")])])
def test_a_monday_is_compared_with_the_monday_before(telemetry, documents, last_week, expected):
    at = released(telemetry)
    use(telemetry, "old", at - timedelta(hours=3), 35, 0.1, 300); use(telemetry, "new", at + timedelta(minutes=5), 34, 0.4, 300)
    assert found(telemetry) == [("release_heavier", "Deployment/web", "cpu")]
    use(telemetry, "older", at - timedelta(days=7, hours=2), 60, last_week, 300)
    # With what is left after the clean-up that the collector runs: pods are gone after two days.
    prune(documents, telemetry, NOW)
    assert telemetry.pod_usage("local", "shop", NOW - timedelta(days=8), NOW - timedelta(days=3)) == []
    assert found(telemetry) == expected


@pytest.mark.parametrize("hours,what", [(0.5, "image"), (30, "image"), (3, "scaled")])
def test_a_version_is_judged_only_after_a_while_and_only_if_something_was_released(telemetry, hours, what):
    at = released(telemetry, hours, what)
    use(telemetry, "old", at - timedelta(hours=3), 35, 0.1, 300); use(telemetry, "new", at + timedelta(minutes=5), 5, 0.1, 900)
    assert found(telemetry) == []


# (days before the release, lines) and the lines of each step after it
@pytest.mark.parametrize("ago,before,after,expected", [
    (0, 0, [30, 30], 1), (0, 60, [30, 30], 0), (0, 0, [5], 0),
    (7, 60, [30, 30], 0),                       # as many a week ago
    (0, 0, [200], 0), (0, 0, [200, 10], 0),     # one burst
])
def test_more_errors_after_a_release(telemetry, backend, ago, before, after, expected):
    from app.logscan import add_line
    logs = MemoryLogStore() if backend == "memory" else PostgresLogStore(TEST_DB_URL)
    at = released(telemetry)
    earlier = at - timedelta(days=ago) + timedelta(hours=1 if ago else -1)
    for moment, count in ((earlier, before), *((at + timedelta(hours=1) + i * STEP, n) for i, n in enumerate(after))):
        groups = {}
        for _ in range(count): add_line(groups, "local", "shop", "Deployment/web", "web-1", "web", moment, "error", "payment failed", "payment failed")
        logs.save("k", moment, list(groups.values()))
    assert len([f for f in found(telemetry, logs=logs) if f[0] == "release_errors"]) == expected


def test_the_findings_reach_the_warnings_once_each(cluster, telemetry):
    cluster.deployments = [deployment(replicas=3)]
    names = ("a", "b", "c")
    start = NOW - timedelta(minutes=50)
    for pod in names[:2]: use(telemetry, pod, start, 10, 0.05, 200)
    use(telemetry, "c", start, 10, 0.9, 900)
    found_now = snapshot(cluster, "shop", NOW)
    found_now["workloads"][0]["pods"] = inventory()[0]["workloads"][0]["pods"]
    result = foresight.scan(cluster, [found_now], telemetry, foresight.ForesightSettings(), NOW, lambda host: None)
    items = [i for i in result["items"] if i["check"] == "pod_differs"]
    assert sorted(i["facts"]["metric"] for i in items) == ["cpu", "memory"] and len({i["id"] for i in items}) == 2 and {i["level"] for i in items} == {"medium"}
