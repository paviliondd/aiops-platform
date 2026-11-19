import httpx
import pytest

from app.iac_cloud import evaluate_deploy_policy


@pytest.mark.parametrize(
    ("result", "expected"),
    [(True, (True, [])), (False, (False, ["opa_iac_deploy_denied"])),
     (None, (False, ["opa_iac_deploy_no_decision"]))],
)
def test_deploy_requires_an_explicit_opa_decision(monkeypatch, result, expected):
    response = httpx.Response(200, json={"result": result}, request=httpx.Request("POST", "http://opa"))
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: response)
    assert evaluate_deploy_policy("dev", 100, 1000, [{"type": "aws_vpc", "actions": ["create"]}]) == expected


def test_deploy_denies_when_opa_unreachable_even_if_client_does_not_require_it(monkeypatch):
    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("unavailable")

    monkeypatch.setattr(httpx, "post", unavailable)
    assert evaluate_deploy_policy("dev", 100, 1000, [{"type": "aws_vpc", "actions": ["create"]}],
                                  require_live_opa=False) == (False, ["opa_engine_unreachable_fail_closed"])
