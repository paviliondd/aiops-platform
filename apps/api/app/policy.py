"""Client goi OPA. Nguyen tac: LOI = TU CHOI (fail closed)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx

DECISION_PATH = "/v1/data/aiops/authz/decision"


@dataclass(frozen=True)
class Decision:
    allow: bool
    reasons: list[str] = field(default_factory=list)


def _deny(reason: str) -> Decision:
    return Decision(False, [reason])


class PolicyClient:
    def __init__(self, base_url: str, timeout: float = 2.0, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)

    def evaluate(self, input_doc: dict[str, Any]) -> Decision:
        try:
            resp = self._client.post(DECISION_PATH, json={"input": input_doc})
            resp.raise_for_status()
            result = resp.json().get("result")
        except Exception:
            return _deny("policy_engine_unavailable")

        if not isinstance(result, dict):
            # OPA tra {} khi khong co ket qua (vd. policy chua nap) -> tu choi
            return _deny("policy_engine_no_decision")
        allow = result.get("allow")
        reasons = result.get("reasons")
        if allow is True and reasons == []:
            return Decision(True, [])
        if not isinstance(reasons, list) or not all(isinstance(r, str) for r in reasons):
            reasons = ["policy_engine_bad_response"]
        return Decision(False, reasons or ["denied"])
