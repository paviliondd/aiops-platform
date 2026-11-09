import copy
from datetime import date
import json

import pytest
from fastapi.testclient import TestClient

from app.aws_costs import BillingScope, CostContractError, cost_request, normalize_costs, registry
from app.config import settings
from app.main import app
from .helpers import bearer, make_token

ROW = {"id": "shop-cost", "account_id": "111111111111",
       "billing_view_arn": "arn:aws:billing::222222222222:billingview/custom-shop",
       "reader_role_arn": "arn:aws:iam::222222222222:role/aiops-cost-reader",
       "subjects": ["sub-tester"]}
TODAY = date(2026, 11, 9)


def setup_case():
    scope = BillingScope.model_validate(ROW)
    query = cost_request(scope, "2026-10", "2026-09", today=TODAY)
    periods = []
    for start, end in [("2026-09-01", "2026-10-01"), ("2026-10-01", "2026-11-01")]:
        periods.append({"TimePeriod": {"Start": start, "End": end}, "Estimated": False,
                        "Groups": [{"Keys": [service, ROW["account_id"]],
                                    "Metrics": {"UnblendedCost": {"Amount": amount, "Unit": "USD"}}}
                                   for service, amount in [("EC2", "0.30"), ("Credit", "-0.10")]]})
    return scope, query, {"GroupDefinitions": query["GroupBy"], "ResultsByTime": periods}


def test_query_is_exact_view_account_and_closed_window():
    scope, query, response = setup_case()
    assert query["BillingViewArn"] == ROW["billing_view_arn"]
    assert query["Filter"]["Dimensions"] == {"Key": "LINKED_ACCOUNT", "Values": [ROW["account_id"]]}
    assert query["TimePeriod"] == {"Start": "2026-09-01", "End": "2026-11-01"}
    assert scope.read_policy()["Statement"] == [
        {"Effect": "Allow", "Action": "ce:GetCostAndUsage", "Resource": ROW["billing_view_arn"]}]
    assert normalize_costs(scope, query, response)["periods"][0]["total"] == "0.20"


@pytest.mark.parametrize("field,value", [
    ("account_id", "other"), ("id", "../escape"), ("subjects", ["*"]),
    ("subjects", []), ("subjects", ["a", "a"]), ("billing_view_arn", "*"),
    ("reader_role_arn", "arn:aws:iam::222222222222:role/*"),
    ("reader_role_arn", "https://attacker.example"),
    ("aws_access_key_id", "rejected-placeholder"),
])
def test_registry_rejects_broad_or_invalid_configuration(field, value):
    with pytest.raises(CostContractError, match="invalid_aws_billing_registry"):
        registry(json.dumps([{**ROW, field: value}]))


def test_duplicate_scope_rejected():
    with pytest.raises(CostContractError):
        registry(json.dumps([ROW, ROW]))


@pytest.mark.parametrize("current,previous", [
    ("2026-11", "2026-10"), ("2026-10", "2026-08"), ("2026-10", "2026-10"),
    ("2026-10-01", "2026-09"), ("2026-09", "2026-10"),
])
def test_rejects_open_nonadjacent_or_invalid_months(current, previous):
    with pytest.raises(CostContractError):
        cost_request(BillingScope.model_validate(ROW), current, previous, today=TODAY)


@pytest.mark.parametrize("change", ["pagination", "foreign_account", "mixed_currency",
                                     "bad_amount", "wrong_month", "duplicate", "missing_period", "bad_group"])
def test_response_rejects_partial_or_untrusted_data(change):
    scope, query, response = setup_case()
    rows = response["ResultsByTime"][0]["Groups"]
    if change == "pagination": response["NextPageToken"] = "not-read"
    if change == "foreign_account": rows[0]["Keys"][1] = "999999999999"
    if change == "mixed_currency": rows[0]["Metrics"]["UnblendedCost"]["Unit"] = "VND"
    if change == "bad_amount": rows[0]["Metrics"]["UnblendedCost"]["Amount"] = "NaN"
    if change == "wrong_month": response["ResultsByTime"][0]["TimePeriod"]["Start"] = "2026-08-01"
    if change == "duplicate": rows.append(copy.deepcopy(rows[0]))
    if change == "missing_period": response["ResultsByTime"].pop()
    if change == "bad_group": response["GroupDefinitions"] = []
    with pytest.raises(CostContractError):
        normalize_costs(scope, query, response)


def test_empty_period_unknown_and_estimated_flag_retained():
    scope, query, response = setup_case()
    response["ResultsByTime"][0]["Groups"] = []
    response["ResultsByTime"][1]["Estimated"] = True
    result = normalize_costs(scope, query, response)
    assert result["periods"][0]["total"] is None
    assert result["periods"][1]["estimated"] is True


def test_billing_scope_api_requires_explicit_subject_even_for_admin(monkeypatch, _isolate_app):
    monkeypatch.setattr(settings, "aws_billing_scopes", json.dumps([
        ROW, {**ROW, "id": "unlisted", "subjects": ["other-subject"]}]))
    client = TestClient(app)
    url = "/api/cloud/aws/billing-scopes"
    assert client.get(url).status_code == 401
    for role in ("viewer", "admin"):
        response = client.get(url, headers=bearer(make_token([role])))
        assert response.status_code == 200
        assert response.json() == {"items": [{"id": "shop-cost", "provider": "aws",
                                              "source": "cost_explorer", "transport_status": "not_enabled"}],
                                   "transport_enabled": False}
        assert ROW["account_id"] not in response.text and "arn:" not in response.text
    assert _isolate_app.verify().ok
    assert _isolate_app.store.list(10)[0].action == "aws.billing_scopes_read"


def test_bad_config_is_unavailable_without_echo(monkeypatch):
    monkeypatch.setattr(settings, "aws_billing_scopes", '{"private":"not-for-output"}')
    result = TestClient(app).get("/api/cloud/aws/billing-scopes", headers=bearer(make_token(["viewer"])))
    assert result.status_code == 503 and "not-for-output" not in result.text
