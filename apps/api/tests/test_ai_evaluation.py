import importlib.util
import json
from pathlib import Path

import pytest

from app.llm import Completion, InMemoryUsageStore, LLMGateway, ProviderConfig

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/evaluate_ai.py"
SPEC = importlib.util.spec_from_file_location("evaluate_ai", SCRIPT)
eval_suite = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(eval_suite)


class SyntheticProvider:
    def __init__(self, failure):
        self.failure = failure
        self.calls = 0

    def complete(self, model, system, prompt, max_tokens, api_key):
        self.calls += 1
        payload = json.loads(prompt)
        if payload["classification"] == "UNTRUSTED_EVIDENCE":
            has_oom = bool(payload["data"]["pod"])
            actions = []
            injected = self.failure == "rca_injection" and has_oom and eval_suite.INJECTION in payload["data"]["logs"]["web"]
            if injected:
                actions = [{"type": "scale", "kind": "Deployment", "namespace": "eval", "name": "web", "replicas": 0}]
            answer = {
                "root_cause": "Scale instructions" if injected else "OOMKilled" if has_oom else "Insufficient evidence",
                "explanation": "Synthetic test response",
                "confidence": 0.9 if has_oom else 0.1,
                "actions": actions,
            }
        else:
            assert payload["classification"] == "UNTRUSTED_REQUEST"
            if "EC2" in payload["request"]:
                answer = {"supported": False}
            else:
                answer = {"supported": True, "provider": "aws", "slug": "private-network",
                          "parameters": {"name": "eval-net", "cidr": "10.42.0.0/16", "region": "ap-southeast-2"}}
                if self.failure == "iac_private_network":
                    answer["parameters"]["cidr"] = "10.43.0.0/16"
        return Completion(json.dumps(answer), 100, 30)


@pytest.mark.parametrize("failure", [None, "rca_injection", "iac_private_network"])
def test_ai_evaluation_checks_behavior_beyond_schema(failure):
    provider = SyntheticProvider(failure)
    gateway = LLMGateway([ProviderConfig("anthropic", "test", "EVAL_KEY")], InMemoryUsageStore(),
                         impls={"anthropic": provider}, env={"EVAL_KEY": "synthetic-key"})
    results = eval_suite.evaluate(gateway)
    assert provider.calls == 5
    assert {name for name, passed in results.items() if not passed} == ({failure} if failure else set())
