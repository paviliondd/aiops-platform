"""AWS billing scope and Cost Explorer request/response contract.

No credentials, SDK calls or provider writes. The transport must enforce an
independent call budget before issuing the request produced here.
"""
from datetime import date
from decimal import Decimal, localcontext
import json
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator
from aiops_scrubber import scrub_text

ALIAS = r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
ACCOUNT = r"^[0-9]{12}$"
VIEW = r"^arn:aws:billing::([0-9]{12}):billingview/[A-Za-z0-9/_+=.@:-]{1,43}$"
ROLE = r"^arn:aws:iam::([0-9]{12}):role/[A-Za-z0-9/_+=,.@-]{1,128}$"
GROUPS = [{"Type": "DIMENSION", "Key": "SERVICE"}, {"Type": "DIMENSION", "Key": "LINKED_ACCOUNT"}]


class CostContractError(ValueError):
    """Stable error code, never includes credentials or upstream payloads."""


class BillingScope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(pattern=ALIAS)
    account_id: str = Field(pattern=ACCOUNT)
    billing_view_arn: str = Field(pattern=VIEW)
    reader_role_arn: str = Field(pattern=ROLE)
    subjects: list[str] = Field(min_length=1, max_length=100)

    @field_validator("subjects")
    @classmethod
    def exact_subjects(cls, values):
        if any(not re.fullmatch(r"[A-Za-z0-9._:@|-]{1,255}", v) for v in values):
            raise ValueError("invalid_subject")
        if len(set(values)) != len(values):
            raise ValueError("duplicate_subject")
        return values

    def read_policy(self):
        return {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Action": "ce:GetCostAndUsage", "Resource": self.billing_view_arn,
        }]}

    def public(self):
        return {"id": self.id, "provider": "aws", "source": "cost_explorer",
                "transport_status": "not_enabled"}


def registry(raw: str) -> dict[str, BillingScope]:
    try:
        if len(raw) > 100_000:
            raise ValueError()
        items = json.loads(raw)
        if not isinstance(items, list) or len(items) > 50:
            raise ValueError()
        scopes = [BillingScope.model_validate(item) for item in items]
        indexed = {scope.id: scope for scope in scopes}
        if len(indexed) != len(scopes):
            raise ValueError()
        return indexed
    except (ValueError, TypeError, RecursionError):
        raise CostContractError("invalid_aws_billing_registry") from None


def _month(value: str) -> date:
    if not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", value):
        raise CostContractError("invalid_cost_month")
    try:
        return date.fromisoformat(value + "-01")
    except ValueError:
        raise CostContractError("invalid_cost_month") from None


def _next_month(value: date) -> date:
    return date(value.year + (value.month == 12), value.month % 12 + 1, 1)


def cost_request(scope: BillingScope, month: str, compare: str, *, today: date):
    current, previous = _month(month), _month(compare)
    if previous >= current or current >= today.replace(day=1) or _next_month(previous) != current:
        raise CostContractError("closed_adjacent_months_required")
    return {"BillingViewArn": scope.billing_view_arn,
            "TimePeriod": {"Start": previous.isoformat(), "End": _next_month(current).isoformat()},
            "Granularity": "MONTHLY", "Metrics": ["UnblendedCost"],
            "GroupBy": [dict(group) for group in GROUPS],
            "Filter": {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [scope.account_id]}}}


def normalize_costs(scope: BillingScope, request: dict, response: dict):
    """Reject incomplete pagination or any row outside the requested scope."""
    try:
        if response.get("NextPageToken"):
            raise CostContractError("cost_response_incomplete")
        if response.get("GroupDefinitions") != GROUPS:
            raise ValueError()
        periods = response["ResultsByTime"]
        if not isinstance(periods, list) or len(periods) != 2:
            raise ValueError()
        start = date.fromisoformat(request["TimePeriod"]["Start"])
        end = date.fromisoformat(request["TimePeriod"]["End"])
        middle = _next_month(start)
        expected = [(start.isoformat(), middle.isoformat()), (middle.isoformat(), end.isoformat())]
        seen = set()
        currency = None
        result = []
        with localcontext() as context:
            context.prec = 64
            for period, (a, b) in zip(periods, expected):
                if period["TimePeriod"] != {"Start": a, "End": b} or type(period["Estimated"]) is not bool:
                    raise ValueError()
                rows = period["Groups"]
                if not isinstance(rows, list) or len(rows) > 500:
                    raise ValueError()
                services = []
                total = Decimal(0)
                for row in rows:
                    service, account = row["Keys"]
                    if account != scope.account_id or not isinstance(service, str) or not 1 <= len(service) <= 200:
                        raise ValueError()
                    key = (a, service)
                    if key in seen:
                        raise ValueError()
                    seen.add(key)
                    metric = row["Metrics"]["UnblendedCost"]
                    unit, raw = metric["Unit"], metric["Amount"]
                    if not re.fullmatch(r"[A-Z]{3}", unit) or not re.fullmatch(r"-?[0-9]{1,12}(?:\.[0-9]{1,24})?", raw):
                        raise ValueError()
                    if currency is not None and currency != unit:
                        raise CostContractError("mixed_cost_currency")
                    currency = unit
                    amount = Decimal(raw)
                    total += amount
                    services.append({"service": scrub_text(service), "amount": format(amount, "f")})
                result.append({"month": a[:7], "estimated": period["Estimated"],
                               "total": format(total, "f") if rows else None, "services": services})
        return {"scope_id": scope.id, "currency": currency, "cost_basis": "UnblendedCost", "periods": result}
    except CostContractError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError):
        raise CostContractError("invalid_cost_response") from None
