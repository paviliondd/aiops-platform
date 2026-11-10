import json
import pytest
from fastapi.testclient import TestClient

from app.deps import get_llm_gateway
from app.main import app
from .helpers import bearer, make_token
from .test_llm import ANTHROPIC_OK, Net, cfg, make_gw


def valid_payload():
    return {
        "source": "csv",
        "month": "2026-10",
        "compare": "2026-09",
        "currency": "USD",
        "total": "150.5",
        "previous": "100.25",
        "delta": "50.25",
        "drivers": [
            {"service": "AmazonEC2", "current": "110.5", "before": "70.25", "delta": "40.25"},
            {"service": "AmazonRDS", "current": "40", "before": "30", "delta": "10"},
        ],
        "question": "Dịch vụ nào tăng mạnh nhất?",
    }


def test_finops_explain_enforces_roles_reconciliation_and_scrubbing():
    llm_output = {
        "summary": "AmazonEC2 và AmazonRDS đóng góp toàn bộ mức tăng 50.25 USD.",
        "key_drivers": [
            {
                "service": "AmazonEC2",
                "direction": "increase",
                "observation": "Tăng 40.25 USD từ 70.25 lên 110.5 USD.",
            }
        ],
        "assumptions": ["Cùng cost basis giữa hai tháng"],
        "missing_evidence": ["Chưa có dữ liệu utilization từng instance"],
    }
    provider = Net(anthropic=(200, {**ANTHROPIC_OK, "content": [{"type": "text", "text": json.dumps(llm_output)}]}))
    gateway, _ = make_gw([cfg()], net=provider)
    app.dependency_overrides[get_llm_gateway] = lambda: gateway
    try:
        client = TestClient(app)
        viewer = bearer(make_token(["viewer"]))
        operator = bearer(make_token(["operator"]))

        assert client.post("/api/finops/explain", headers=viewer, json=valid_payload()).status_code == 403
        assert provider.calls == []

        res = client.post("/api/finops/explain", headers=operator, json=valid_payload())
        assert res.status_code == 200
        assert res.headers["cache-control"] == "private, no-store"
        body = res.json()
        assert body["key_drivers"][0]["service"] == "AmazonEC2"
        assert len(provider.calls) == 1
        assert b"UNTRUSTED_COST_SUMMARY" in provider.calls[0].content
    finally:
        app.dependency_overrides.pop(get_llm_gateway, None)


@pytest.mark.parametrize(
    ("mutator", "expected_code"),
    [
        (lambda p: p.update({"delta": "999.00"}), "finops_reconciliation_mismatch"),
        (lambda p: p["drivers"][0].update({"delta": "1.00"}), "finops_reconciliation_mismatch"),
        (lambda p: p.update({"compare": "2026-10"}), "finops_reconciliation_mismatch"),
        (lambda p: p.update({"question": "password=super-secret-value-123"}), "finops_sensitive_input"),
    ],
)
def test_finops_explain_rejects_unreconciled_or_sensitive_input(mutator, expected_code):
    client = TestClient(app)
    operator = bearer(make_token(["operator"]))
    payload = valid_payload()
    mutator(payload)
    res = client.post("/api/finops/explain", headers=operator, json=payload)
    assert res.status_code == 422
    assert res.json() == {"detail": {"code": expected_code}}


@pytest.mark.parametrize(
    "bad_output",
    [
        {
            "summary": "Hallucinated service",
            "key_drivers": [{"service": "UnlistedService", "direction": "increase", "observation": "Not in input"}],
            "assumptions": [],
            "missing_evidence": [],
        },
        {"summary": "Command injection", "command": "aws ec2 terminate-instances"},
    ],
)
def test_finops_explain_rejects_hallucinated_services_or_schema_violations(bad_output):
    provider = Net(anthropic=(200, {**ANTHROPIC_OK, "content": [{"type": "text", "text": json.dumps(bad_output)}]}))
    gateway, _ = make_gw([cfg()], net=provider)
    app.dependency_overrides[get_llm_gateway] = lambda: gateway
    try:
        client = TestClient(app)
        operator = bearer(make_token(["operator"]))
        res = client.post("/api/finops/explain", headers=operator, json=valid_payload())
        assert res.status_code == 502
        assert res.json() == {"detail": {"code": "finops_explanation_invalid"}}
    finally:
        app.dependency_overrides.pop(get_llm_gateway, None)
