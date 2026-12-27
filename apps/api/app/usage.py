"""CPU and memory per pod over time, shaped for charts. A missing step stays missing: it is never drawn as zero."""
from __future__ import annotations

from datetime import timedelta

from .telemetry import SIZES

STEP = timedelta(minutes=5)
FRESH = timedelta(minutes=12)  # two steps and some delay; older than this means the pod stopped or measuring did
MAX_PODS = 200
SPARK = 48  # points per pod in the list


def points(rows, limit) -> list[list]:
    """[time, average CPU, highest CPU, highest memory], merged into at most `limit` steps."""
    if not rows: return []
    first, last = rows[0]["bucket"], rows[-1]["bucket"]
    width = max(1, -(-(int((last - first) / STEP) + 1) // limit))
    merged: dict[int, list] = {}
    for r in rows: merged.setdefault(int((r["bucket"] - first) / STEP) // width, []).append(r)
    return [[(first + STEP * width * i).isoformat(), round(sum(r["cpu_sum"] for r in group) / sum(r["samples"] for r in group), 4),
             round(max(r["cpu_max"] for r in group), 4), round(max(r["memory_max"] for r in group))] for i, group in sorted(merged.items())]


def share(used, limit):
    return round(100 * used / limit, 1) if limit else None


def speed(row, key):
    """Bytes per second; None when nobody measured it."""
    return round(row[key] / row["network_samples"], 1) if row["network_samples"] and row[key] is not None else None


def pod_view(rows, now, limit) -> dict:
    last = rows[-1]
    cpu = last["cpu_sum"] / last["samples"]
    return {"pod": last["pod"], "workload": last["workload"], "live": now - last["bucket"] <= FRESH, "measured_at": last["bucket"].isoformat(), **{k: last[k] for k in SIZES},
            "cpu": round(cpu, 4), "memory": round(last["memory_max"]), "cpu_peak": round(max(r["cpu_max"] for r in rows), 4), "memory_peak": round(max(r["memory_max"] for r in rows)),
            "rx": speed(last, "rx_sum"), "tx": speed(last, "tx_sum"), "storage": last["storage_max"], "network": [[r["bucket"].isoformat(), speed(r, "rx_sum"), speed(r, "tx_sum")] for r in rows if r["network_samples"]] if limit > SPARK else [],
            "cpu_percent": share(cpu, last["cpu_limit"]), "memory_percent": share(last["memory_max"], last["memory_limit"]), "points": points(rows, limit)}


def report(rows, now, limit=SPARK) -> dict:
    """rows: one namespace, in time order."""
    by_pod: dict[str, list] = {}
    totals: dict = {}
    for r in rows:
        by_pod.setdefault(r["pod"], []).append(r)
        whole = totals.setdefault(r["bucket"], [0.0, 0.0])
        whole[0] += r["cpu_sum"] / r["samples"]; whole[1] += r["memory_max"]
    pods = [pod_view(found, now, limit) for found in by_pod.values()]
    # Pods closest to their limit first: those are the ones that get killed or slowed down.
    pods.sort(key=lambda p: (not p["live"], -max(p["memory_percent"] or 0, p["cpu_percent"] or 0), -p["memory"], p["pod"]))
    return {"measured": bool(rows), "step_seconds": int(STEP.total_seconds()), "pods": pods[:MAX_PODS], "total_pods": len(pods), "live_pods": sum(p["live"] for p in pods),
            "totals": [[at.isoformat(), round(cpu, 4), round(cpu, 4), round(memory)] for at, (cpu, memory) in sorted(totals.items())]}
