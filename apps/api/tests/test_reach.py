"""A connection that does not answer says why: no such name, a port nobody listens on, or silence."""
import socket

import pytest

from app import connections, inventory, reach
from app.config import settings

from .fakes import documents  # noqa: F401

HOST = "loki.monitoring.svc"


def seen(documents, *services, cluster="local"):  # noqa: F811
    for ns, name, ports in services:
        old = documents.get(inventory.KIND, f"{cluster}/{ns}") or {"cluster_id": cluster, "namespace": ns, "services": []}
        documents.put(inventory.KIND, f"{cluster}/{ns}", {**old, "services": [*old["services"], {"name": name, "ports": ports}]})


def ask(documents, name, port="open", host=HOST, at=3100):  # noqa: F811
    return reach.explain(host, at, documents, lookup=lambda *a: name, dial=lambda *a: port)


def test_a_service_that_does_not_exist_is_named_with_what_does(documents):  # noqa: F811
    assert ask(documents, "missing") == ("connection_service_missing", {"host": HOST, "port": 3100, "namespace": "monitoring", "service": "loki"})
    seen(documents, ("monitoring", "loki-gateway", [80]), ("monitoring", "grafana", [3000]), ("shop", "web", [80]))
    assert ask(documents, "missing")[1]["near"] == ["grafana.monitoring", "loki-gateway.monitoring"]
    seen(documents, ("logging", "loki", [3100]))
    assert ask(documents, "missing")[1]["near"] == ["loki.logging"]  # the right name in another namespace comes first
    assert ask(documents, "missing", host="loki.example.com") == ("connection_name_unknown", {"host": "loki.example.com", "port": 3100})


def test_a_service_of_another_cluster_is_not_called_missing(documents):  # noqa: F811
    seen(documents, ("monitoring", "loki", [3100]), cluster="second")
    code, facts = ask(documents, "missing")
    assert code == "connection_service_elsewhere" and facts["cluster"] == "second"


def test_a_wrong_port_lists_the_right_ones(documents):  # noqa: F811
    assert ask(documents, "found", "closed")[0] == "connection_port_closed" and ask(documents, "found", "silent")[0] == "connection_port_silent"
    seen(documents, ("monitoring", "loki", [80, 9095]))
    assert ask(documents, "found", "silent") == ("connection_port_missing", {"host": HOST, "port": 3100, "ports": [80, 9095]})
    assert ask(documents, "found", "closed", at=80)[0] == "connection_port_closed" and ask(documents, "found", "open")[0] == "connection_wrong_answer"


def test_nothing_is_claimed_when_it_cannot_be_known(documents):  # noqa: F811
    assert ask(documents, "unsure") is None and ask(documents, "found", "unsure") is None and ask(documents, "missing", host="") is None


def test_the_real_checks_tell_open_closed_and_missing_apart():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0)); server.listen(1); port = server.getsockname()[1]
        assert reach.dial("127.0.0.1", port) == "open" and reach.lookup("127.0.0.1", port) == "found"
    assert reach.dial("127.0.0.1", port) == "closed"


@pytest.mark.parametrize("errno,said", [(socket.EAI_NONAME, "missing"), (socket.EAI_AGAIN, "unsure")])
def test_a_dns_server_that_is_down_does_not_mean_the_name_is_wrong(monkeypatch, errno, said):
    def fail(*a, **k): raise socket.gaierror(errno, "x")
    monkeypatch.setattr(socket, "getaddrinfo", fail)
    assert reach.lookup("x.example.com", 80) == said


def test_only_a_test_without_an_answer_is_looked_into(documents, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "local_auth_secret", "s" * 40)
    connections.save(documents, "loki", "main", {"url": f"http://{HOST}:3100"}, True, "admin")
    asked = []
    def explain(host, port, _): asked.append((host, port)); return "connection_port_closed", {"host": host, "port": port}
    monkeypatch.setattr(connections, "probe", lambda *a, **k: "connection_denied")
    assert connections.test(documents, "loki:main", explain=explain)["code"] == "connection_denied" and not asked
    monkeypatch.setattr(connections, "probe", lambda *a, **k: "connection_unreachable")
    result = connections.test(documents, "loki:main", explain=explain)
    assert asked == [(HOST, 3100)] and result["code"] == "connection_port_closed" and documents.get(connections.KIND, "loki:main")["test"] == result
    assert connections.test(documents, "loki:main", explain=lambda *a: None)["code"] == "connection_unreachable"


def test_where_an_address_leads():
    assert connections.destination({"url": "https://prom.example.com/api"}) == ("prom.example.com", 443) and connections.destination({"base_url": "http://ollama.ai.svc:11434/v1"}) == ("ollama.ai.svc", 11434)
    assert connections.destination({"smtp_host": "smtp.example.com"}) == ("smtp.example.com", 465) and connections.destination({"chat_id": "1"}) is None
    assert connections.destination({"url": "http://host:notaport"}) is None
