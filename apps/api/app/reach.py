"""Why an address does not answer: no such name, nothing on that port, or no reply at all.

Asked only after a connection test failed, for the host that test already tried. It looks the name up, opens one TCP connection and
closes it without sending anything. Inside Kubernetes a Service that does not exist has no name in DNS, which needs no permission to see.
"""
from __future__ import annotations

import socket
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as Late

from . import inventory

WAIT = 4
LISTED = 8
UNKNOWN = {getattr(socket, name) for name in ("EAI_NONAME", "EAI_NODATA") if hasattr(socket, name)}


def lookup(host, port) -> str:
    """'found', 'missing' or 'unsure' when DNS itself does not answer."""
    pool = ThreadPoolExecutor(1)
    try: pool.submit(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM).result(WAIT); return "found"
    except socket.gaierror as error: return "missing" if error.errno in UNKNOWN else "unsure"
    except (Late, OSError, UnicodeError): return "unsure"
    finally: pool.shutdown(wait=False)


def dial(host, port) -> str:
    try:
        with socket.create_connection((host, port), WAIT): return "open"
    except ConnectionRefusedError: return "closed"
    except TimeoutError: return "silent"
    except OSError: return "unsure"


def service_of(host) -> tuple[str, str] | None:
    """(namespace, name) of an address inside the cluster."""
    parts = host.rstrip(".").split(".")
    return (parts[1], parts[0]) if len(parts) >= 3 and parts[2] == "svc" and all(parts[:2]) else None


def explain(host, port, documents, *, lookup=lookup, dial=dial) -> tuple[str, dict] | None:
    """(code, facts for the sentence), or None when nothing more can be said."""
    if not host: return None
    facts = {"host": host, "port": port}
    service, name = service_of(host), lookup(host, port)
    known = [(s["cluster_id"], s["namespace"], x) for _, s in documents.list(inventory.KIND, 5000) for x in s.get("services") or []] if service else []
    same = [x for x in known if x[1] == service[0] and x[2]["name"] == service[1]] if service else []
    if name == "missing":
        if not service: return "connection_name_unknown", facts
        facts |= {"namespace": service[0], "service": service[1]}
        if same: return "connection_service_elsewhere", {**facts, "cluster": same[0][0]}
        # The same name in another namespace is the likeliest mistake, then whatever else this namespace offers.
        near = sorted({f"{x['name']}.{ns}" for _, ns, x in known if x["name"] == service[1]}) or sorted({f"{x['name']}.{ns}" for _, ns, x in known if ns == service[0]})
        return "connection_service_missing", {**facts, **({"near": near[:LISTED]} if near else {})}
    if name != "found": return None
    state = dial(host, port)
    if state not in ("closed", "silent"): return ("connection_wrong_answer", facts) if state == "open" else None
    ports = sorted({int(p) for x in same for p in x[2].get("ports") or [] if p})
    if ports and port not in ports: return "connection_port_missing", {**facts, "ports": ports[:LISTED]}
    return "connection_port_closed" if state == "closed" else "connection_port_silent", facts
