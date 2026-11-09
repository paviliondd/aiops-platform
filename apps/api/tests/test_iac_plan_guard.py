import hashlib
import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/verify_iac_plan.py"
spec = importlib.util.spec_from_file_location("verify_iac_plan", SCRIPT)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def test_modified_plan_is_rejected_before_terraform(monkeypatch, tmp_path):
    plan = tmp_path / "original.tfplan"
    plan.write_bytes(b"replaced")
    approved = hashlib.sha256(b"approved").hexdigest()
    monkeypatch.setattr(guard.subprocess, "run", lambda *args, **kwargs: pytest.fail("ran Terraform"))
    with pytest.raises(guard.PlanRejected, match="mismatch"):
        guard.verify(plan, approved, tmp_path, tmp_path / "policy.rego")


@pytest.mark.parametrize("decision", [b"true\n", b"false\n", b"undefined\n"])
def test_verifier_uses_the_digest_matched_copy_and_requires_explicit_allow(decision, monkeypatch, tmp_path):
    original = b"approved plan content"
    plan = tmp_path / "original.tfplan"
    plan.write_bytes(original)
    digest = hashlib.sha256(original).hexdigest()

    def run(argv, **kwargs):
        if argv[0] == "terraform":
            plan.write_bytes(b"mutated after approval verification")
            assert Path(argv[-1]).read_bytes() == original
            kwargs["stdout"].write(b'{"format_version":"1.2"}')
        else:
            assert argv[0] == "opa"
            assert Path(argv[argv.index("--input") + 1]).is_file()
        return subprocess.CompletedProcess(argv, 0, stdout=decision)

    monkeypatch.setattr(guard.subprocess, "run", run)
    if decision == b"true\n":
        assert guard.verify(plan, digest, tmp_path, tmp_path / "policy.rego") == digest
    else:
        with pytest.raises(guard.PlanRejected, match="policy denied"):
            guard.verify(plan, digest, tmp_path, tmp_path / "policy.rego")
