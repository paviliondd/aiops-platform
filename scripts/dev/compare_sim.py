"""How often do the release and twin comparisons of apps/api/app/compare.py warn, on simulated load? Run it before and after changing a limit.

The load is invented (day and week rhythm, noise, bursts of errors), so use it to compare two versions of the rules, not as the
rate on a real cluster. About 20 s for 300 releases a line, in the test image:

  docker run --rm -v "$PWD:/r:ro" -e PYTHONDONTWRITEBYTECODE=1 $(docker images -q aiops-check | head -1) python /r/scripts/dev/compare_sim.py 300
"""
import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("apps/api", "packages/scrubber", "packages/actions-schema", "workers/sandbox-runner")]
from app import compare as c  # noqa: E402

MB, S, D = 2**20, timedelta(minutes=5), timedelta(days=1)
MON = datetime(2026, 12, 14, tzinfo=timezone.utc)


class Load:
    """Traffic of one workload: the hour, the weekend, and noise per day and per hour."""
    def __init__(s, r):
        s.r, s.peak, s.week, s.day = r, r.uniform(1.5, 8), r.choice([.25, .4, .7, 1, 1.3]), {}
        s.hour = {}
    def __call__(s, t):
        d = t.date(); h = (d, t.hour)
        if d not in s.day: s.day[d] = s.r.lognormvariate(0, .15)
        if h not in s.hour: s.hour[h] = s.r.lognormvariate(0, .12)
        x = .5 - .5 * math.cos((t.hour + t.minute / 60 - 3) / 24 * 2 * math.pi)
        return (1 + (s.peak - 1) * x) / s.peak * s.day[d] * s.hour[h] * (s.week if d.weekday() > 4 else 1)


def hourly(rows):
    """What usage_samples keeps for 35 days: the busiest pod, per hour. Single pods are gone after two days."""
    steps, hours = {}, {}
    for r in rows: steps.setdefault(r["bucket"], []).append(r)
    for t, pods in steps.items():
        h = hours.setdefault(c.hour_of(t), {"hour": c.hour_of(t), "container": "app", "samples": 0, "cpu_sum": 0, "memory_max": 0})
        h["samples"] += 1; h["cpu_sum"] += max(p["cpu_sum"] for p in pods); h["memory_max"] = max(h["memory_max"], *(p["memory_max"] for p in pods))
    return list(hours.values())


def one(args):
    """One release: which warnings came up at any of seven looks in its first hours."""
    seed, weekday, heavier, more = args
    r = random.Random(seed); L = Load(r)
    at = MON + D * (7 + weekday) + timedelta(hours=r.uniform(8, 18))
    cpu, mem, dyn = r.uniform(.15, 1.5), r.uniform(200, 900), r.uniform(0, .5)
    rate = 10 ** r.uniform(-.3, 1.5)
    def usage(a, b, new):
        t, out = c.bucket_of(a), []
        while t < b:
            l = L(t); k = heavier if new else 1
            for p in range(3): out.append({"pod": str(p), "bucket": t, "samples": 1, "cpu_sum": k * cpu * (.05 + l) * r.lognormvariate(0, .1), "memory_max": k * mem * MB * (1 + dyn * l) * r.lognormvariate(0, .03)})
            t += S
        return out
    def errs(a, b, new):
        t, out = a, []
        while t < b:
            n = rate / 12 * L(t) * (more if new else 1); n = sum(r.random() < n / 40 for _ in range(40)) if n < 20 else int(n)
            if r.random() < .03 / 12: n += r.randint(20, 200)
            if n: out.append((t, n))
            t += S
        return out
    six = timedelta(hours=7)
    old = usage(at - six, at, 0) + usage(at - D, at - D + six, 0)
    week = usage(at - 7 * D - timedelta(hours=1), at - 7 * D + six, 0)
    new = usage(at, at + six, 1)
    es = errs(at - six, at, 0) + errs(at - D, at - D + six, 0) + errs(at - 7 * D, at - 7 * D + six, 0) + errs(at, at + six, 1)
    hit = {"cpu": 0, "memory": 0, "errors": 0}
    for h in (1, 1.5, 2, 3, 4, 5, 6.5):
        now = at + timedelta(hours=h)
        ran = [x for x in new if x["bucket"] < now]
        for f in c.release(old + ran, at, now, hourly(week + ran)): hit[f["metric"]] = 1
        if c.errors([e for e in es if e[0] < now], at, now): hit["errors"] = 1
    return hit


def twin(seed):
    """Pods that do the same work, but get an uneven share of it."""
    r = random.Random(seed); L = Load(r); now = MON + D * 8 + timedelta(hours=r.uniform(0, 24)); n = r.choice([3, 5, 10])
    sigma = r.choice([.1, .3, .5]); w = [r.lognormvariate(0, sigma) for _ in range(n)]; cpu = r.uniform(.1, 1.5); rows = []
    for i in range(1, 11):
        t = c.bucket_of(now - i * S)
        for p in range(n): rows.append({"pod": str(p), "bucket": t, "samples": 1, "cpu_sum": cpu * w[p] * L(t) * r.lognormvariate(0, .15), "memory_max": 400 * MB * (1 + .3 * (w[p] - 1)) * r.lognormvariate(0, .05)})
    return bool(c.twins(rows, {str(p) for p in range(n)}, now))


if __name__ == "__main__":
    N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    with ProcessPoolExecutor(4) as ex:
        print("% of releases that raise the warning at least once")
        for name, k, m in (("nothing changed", 1, 1), ("cpu+memory x1.6, errors x5", 1.6, 5), ("cpu+memory x2, errors x10", 2, 10)):
            for days, label in (((0,), "Monday"), ((1, 2, 3, 4), "Tue-Fri"), ((5,), "Saturday")):
                got = list(ex.map(one, [(i, days[i % len(days)], k, m) for i in range(N)], chunksize=20))
                print(f"{name:28} {label:9}", {q: round(100 * sum(g[q] for g in got) / N, 1) for q in got[0]}, flush=True)
        t = list(ex.map(twin, range(4 * N), chunksize=50)); print("twins, same work, uneven load:", round(100 * sum(t) / len(t), 2))
