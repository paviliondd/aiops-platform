"""Bounded instant queries against the Prometheus configured for a cluster. Read-only."""
from __future__ import annotations

import base64
import json
import math
import ssl

import httpx

from .clusters import ClusterError
from .runtime_env import ENV

MAX_BYTES = 2_000_000


def headers(cfg, env=None) -> dict:
    """What a protected Prometheus asks for. A configured credential that is missing stops the request instead of going out without it."""
    env = ENV if env is None else env
    if not cfg.prometheus_token_env: return {}
    secret = env.get(cfg.prometheus_token_env, "")
    if not secret: raise ClusterError("prometheus_credential_missing", 409)
    if cfg.prometheus_username_env: return {"Authorization": "Basic " + base64.b64encode(f"{env.get(cfg.prometheus_username_env, '')}:{secret}".encode()).decode()}
    return {"Authorization": "Bearer " + secret}


def query(cfg, expression, transport=None, limit=500, env=None) -> list[tuple[dict, float]]:
    """(labels, value) rows. Raises ClusterError when Prometheus is missing, unreachable or rejects the query."""
    if not cfg.prometheus_url: raise ClusterError("prometheus_not_configured", 409)
    try:
        context = ssl.create_default_context(cafile=cfg.prometheus_ca_file) if cfg.prometheus_ca_file else True
        with httpx.Client(timeout=10, trust_env=False, follow_redirects=False, transport=transport, verify=context, headers=headers(cfg, env)) as client:
            with client.stream("POST", cfg.prometheus_url.rstrip("/") + "/api/v1/query", data={"query": expression}) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES: raise ClusterError("prometheus_response_too_large", 502)
                if response.status_code in (400, 422): raise ClusterError("prometheus_query_rejected", 422)
                if response.status_code in (401, 403): raise ClusterError("prometheus_denied", 502)
                if response.status_code != 200: raise ClusterError("prometheus_unavailable", 502)
        data = json.loads(body)["data"]
        rows = data["result"] if data["resultType"] == "vector" else [{"metric": {}, "value": data["result"]}] if data["resultType"] == "scalar" else []
        values = [(row["metric"], float(row["value"][1])) for row in rows[:limit]]
        return [(labels, value) for labels, value in values if math.isfinite(value)]
    except ClusterError:
        raise
    except Exception:
        raise ClusterError("prometheus_unavailable", 502) from None


def single(cfg, expression, transport=None) -> float | None:
    rows = query(cfg, expression, transport)
    return rows[0][1] if len(rows) == 1 else None
