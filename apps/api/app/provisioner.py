"""Runs Terraform for approved stacks. A service of its own: no Kubernetes permission, and nobody can call it.

It looks into the database for work, exchanges the stored access key for a session of one hour and starts Terraform with that session
alone. The process sees neither the key nor the database password. State is saved encrypted after every run and every few seconds
while resources are being created, so a crash never leaves something in the account that nobody remembers.

python -m app.provisioner
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from aiops_scrubber import scrub_text

from . import aws_setup, connections, infra
from .deps import get_audit_service, get_documents, get_status_store

log = logging.getLogger("aiops.provisioner")
WORDS = {"no-op": None, "read": None, "create": "create", "update": "update", "delete": "delete"}
PLAN_SECONDS, APPLY_SECONDS, POLL, SYNC = 900, 3300, 3, 10
SAFE_ADDRESS = re.compile(r"[A-Za-z0-9_.\-\[\]\"/: ]{1,200}")


def summary(document: dict) -> dict:
    """Counts and names of what the plan would do. Values stay out: they can be secret."""
    counts, changes = {"create": 0, "update": 0, "replace": 0, "delete": 0}, []
    for change in document.get("resource_changes") or []:
        if change.get("mode") == "data": continue
        actions = [a for a in change["change"]["actions"]]
        what = "replace" if {"create", "delete"} <= set(actions) else next((WORDS.get(a) for a in actions if WORDS.get(a)), None)
        if what is None: continue
        counts[what] += 1
        address = change["address"] if SAFE_ADDRESS.fullmatch(change["address"]) else change["type"]
        changes.append({"address": address, "type": change["type"], "action": what})
    order = {"delete": 0, "replace": 1, "update": 2, "create": 3}
    return {"counts": counts, "changes": sorted(changes, key=lambda c: (order[c["action"]], c["address"]))[:300]}


def problems(output: str) -> list[str]:
    """The error titles Terraform reported, without values, addresses of accounts or anything that looks like a key."""
    found = []
    for line in output.splitlines():
        try: item = json.loads(line)
        except ValueError: continue
        diagnostic = item.get("diagnostic") or {}
        if diagnostic.get("severity") != "error": continue
        detail = re.sub(r"\s+", " ", str(diagnostic.get("detail") or ""))
        text = str(diagnostic.get("summary") or "") + (": " + detail if detail else "")
        found.append(re.sub(r"\b\d{12}\b", "…", scrub_text(text))[:400])
    return list(dict.fromkeys(found))[:8]


def session(values, secrets, connect=None) -> dict:
    """An hour as the deploy role. The long-lived key goes no further than this function."""
    from . import aws_watch
    from botocore.exceptions import BotoCoreError, ClientError
    key = {"AccessKeyId": secrets["access_key_id"], "SecretAccessKey": secrets["secret_access_key"], "SessionToken": None}
    sts = (connect or aws_watch.Reader._connect)("sts", values["region"], key)
    try: answer = sts.assume_role(RoleArn=values["role_arn"], RoleSessionName="aiops-deployer", DurationSeconds=3600, **({"ExternalId": secrets["external_id"]} if secrets.get("external_id") else {}))
    except ClientError as error: raise infra.InfraError("aws_access_denied" if error.response.get("Error", {}).get("Code") in ("AccessDenied", "InvalidClientTokenId", "SignatureDoesNotMatch") else "aws_request_failed") from None
    except BotoCoreError: raise infra.InfraError("aws_unreachable") from None
    if answer["AssumedRoleUser"]["Arn"].split(":")[4] != values["account_id"]: raise infra.InfraError("aws_wrong_account")
    return answer["Credentials"]


class Runner:
    def __init__(self, documents, audit, *, binary="terraform", cache=None, connect=None, extra_env=None):
        self.documents, self.audit, self.binary, self.cache, self.connect, self.extra_env, self.process, self.stopping = documents, audit, binary, cache, connect, extra_env or {}, None, False

    # ------------------------------------------------------------ one Terraform command
    def environment(self, folder: Path, credentials, document) -> dict:
        part = aws_setup.partition(document["region"])
        cache = {"TF_PLUGIN_CACHE_DIR": str(self.cache)} if self.cache else {}
        return {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(folder), "TMPDIR": str(folder), "TF_IN_AUTOMATION": "1", "CHECKPOINT_DISABLE": "1", "TF_INPUT": "0", **cache,
                "AWS_ACCESS_KEY_ID": credentials["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": credentials["SecretAccessKey"], "AWS_SESSION_TOKEN": credentials["SessionToken"], "AWS_REGION": document["region"],
                "AWS_EC2_METADATA_DISABLED": "true", "TF_VAR_permissions_boundary": f"arn:{part}:iam::{document['account_id']}:policy/{aws_setup.BOUNDARY}", **self.extra_env}

    def run(self, folder, env, *arguments, seconds, each=None) -> tuple[int, str]:
        """(exit code, output). each() runs every few seconds, to save progress and to show that this service is alive."""
        output = folder / "output.log"
        with output.open("wb") as sink:
            self.process = subprocess.Popen([self.binary, *arguments], cwd=folder / "code", env=env, stdout=sink, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
            until = time.monotonic() + seconds
            while True:
                try: code = self.process.wait(timeout=SYNC); break
                except subprocess.TimeoutExpired:
                    # Losing the database for a moment must not abandon Terraform in the middle of its work.
                    try:
                        if each: each(output)
                    except Exception as error: log.warning("progress_not_saved type=%s", type(error).__name__)
                    if time.monotonic() > until:
                        # An interrupt lets Terraform finish the call it is in and write its state. Killing it would lose track of resources.
                        self.process.send_signal(signal.SIGINT); until = time.monotonic() + 600
        self.process = None
        with output.open("rb") as source:
            source.seek(max(0, output.stat().st_size - 4_000_000))
            return code, source.read().decode("utf-8", "replace")

    def insist(self, work):
        """Until it succeeds. What was just created in AWS is known only here, so giving up is not an option."""
        wait, stopped = 1, None
        while True:
            try: return work()
            except infra.InfraError: raise
            except Exception as error:
                if self.stopping: stopped = stopped or time.monotonic()
                if stopped and time.monotonic() - stopped > 300: raise  # Kubernetes ends this pod soon after
                log.warning("result_not_saved type=%s retry_in=%s", type(error).__name__, wait); time.sleep(wait); wait = min(wait * 2, 30)

    # ------------------------------------------------------------ one job
    def claim(self):
        for name, document in self.documents.list(infra.KIND):
            if document["status"] not in infra.WAITING: continue

            def take(d):
                if d["status"] not in infra.WAITING: raise infra.InfraError("already_taken")
                return {**d, "status": {"plan_waiting": "planning", "apply_waiting": "applying"}[d["status"]], "lease": time.time() + infra.LEASE.total_seconds(), "progress": None}
            try: return infra.changed(self.documents, name, take)
            except infra.InfraError: continue
        return None

    def recover(self):
        """Work that a stopped process left behind. What it had created is in the saved state; a new plan continues from there."""
        for name, document in self.documents.list(infra.KIND):
            if document["status"] in infra.RUNNING and document.get("lease", 0) < time.time():
                state = infra.get_blob(self.documents, name, "state")
                known = infra.resources_in(state) if state else document["resources"]
                infra.changed(self.documents, name, lambda d, known=known: infra.event({**d, "resources": known, "status": "failed", "plan": None, "error": {"code": "run_interrupted", "lines": []}}, "provisioner", "interrupted"))
                self.audit.record("provisioner", "infra.interrupted", name, {})

    def save_state(self, name, folder):
        state = folder / "code" / "terraform.tfstate"
        try: raw = state.read_bytes()
        except OSError: return None
        try: resources = infra.resources_in(raw)
        except ValueError: return None  # Terraform is writing it at this moment
        infra.put_blob(self.documents, name, "state", raw)
        return resources

    def work(self, document):
        name, applying = document["name"], document["status"] == "applying"
        folder = Path(tempfile.mkdtemp(prefix="stack-")); os.chmod(folder, 0o700)
        try:
            values, secrets = connections.credentials(self.documents, document["connection"], "aws_deploy")
            if (values["account_id"], values["region"]) != (document["account_id"], document["region"]): raise infra.InfraError("connection_changed")
            env = self.environment(folder, session(values, secrets, self.connect), document); del secrets
            code = folder / "code"; code.mkdir()
            # Checked again here: this process trusts nothing but its own reading of the code.
            for file, text in infra.runnable(document["files"]).items(): (code / file).write_text(text, encoding="utf-8")
            state = infra.get_blob(self.documents, name, "state")
            if state: (code / "terraform.tfstate").write_bytes(state)
            result = self.apply(document, folder, code, env) if applying else self.plan(document, folder, code, env)
        except (infra.InfraError, connections.ConnectionProblem) as error: result = {"status": "failed", "plan": None, "error": {"code": error.code, "lines": getattr(error, "lines", [])}}
        except Exception as error:
            log.warning("stack_failed name=%s type=%s", name, type(error).__name__)
            result = {"status": "failed", "plan": None, "error": {"code": "run_failed", "lines": []}}
        finally: shutil.rmtree(folder, ignore_errors=True)
        what = f"infra.{'apply' if applying else 'plan'}_{'failed' if result['status'] == 'failed' else 'finished'}"
        self.insist(lambda: infra.changed(self.documents, name, lambda d: infra.event({**d, **result, "progress": None}, "provisioner", what.partition(".")[2])))
        self.audit.record("provisioner", what, name, {"operation": document["operation"], "resources": result.get("resources"), "code": (result.get("error") or {}).get("code")})
        return result

    def alive(self, name, resources=None, **progress):
        infra.changed(self.documents, name, lambda d: {**d, "resources": d["resources"] if resources is None else resources, "lease": time.time() + infra.LEASE.total_seconds(), **({"progress": progress} if progress else {})})

    def refuse(self, code, output):
        error = infra.InfraError(code); error.lines = problems(output)
        raise error

    def init(self, name, folder, env, lock=None):
        if lock: (folder / "code" / ".terraform.lock.hcl").write_bytes(lock)
        code, output = self.run(folder, env, "init", "-json", *(["-lockfile=readonly"] if lock else []), seconds=PLAN_SECONDS, each=lambda _: self.alive(name))
        if code: self.refuse("terraform_init_failed", output)

    def plan(self, document, folder, code, env):
        name = document["name"]; self.init(name, folder, env)
        status, output = self.run(folder, env, "plan", "-json", "-lock=false", "-out=plan.bin", *(["-destroy"] if document["operation"] == "destroy" else []), seconds=PLAN_SECONDS, each=lambda _: self.alive(name))
        if status: self.refuse("terraform_plan_failed", output)
        status, shown = self.show(folder, env)
        if status: self.refuse("terraform_plan_failed", "")
        raw = (code / "plan.bin").read_bytes()
        infra.put_blob(self.documents, name, "plan", json.dumps({"plan": raw.hex(), "lock": (code / ".terraform.lock.hcl").read_text()}).encode())
        found = summary(shown)
        return {"status": "planned" if any(found["counts"].values()) else "unchanged", "plan": {"sha256": hashlib.sha256(raw).hexdigest(), "at": infra.now().isoformat(), **found}, "error": None}

    def show(self, folder, env):
        done = subprocess.run([self.binary, "show", "-json", "plan.bin"], cwd=folder / "code", env=env, capture_output=True, timeout=300, check=False)
        return done.returncode, json.loads(done.stdout) if done.returncode == 0 else {}

    def apply(self, document, folder, code, env):
        name, saved = document["name"], json.loads(infra.get_blob(self.documents, document["name"], "plan") or b"{}")
        raw = bytes.fromhex(saved.get("plan", ""))
        if hashlib.sha256(raw).hexdigest() != document["plan"]["sha256"]: raise infra.InfraError("plan_changed")
        self.init(name, folder, env, saved["lock"].encode()); (code / "plan.bin").write_bytes(raw)
        total = sum(document["plan"]["counts"].values())

        def each(output):
            self.alive(name, self.save_state(name, folder), done=output.read_bytes().count(b'"type":"apply_complete"'), total=total)
        status, output = self.run(folder, env, "apply", "-json", "-lock=false", "plan.bin", seconds=APPLY_SECONDS, each=each)
        resources = self.insist(lambda: self.save_state(name, folder))
        resources = document["resources"] if resources is None else resources
        self.insist(lambda: self.documents.delete(infra.BLOB, f"{name}/plan"))
        if status: return {"status": "failed", "plan": None, "resources": resources, "error": {"code": "terraform_apply_failed", "lines": problems(output)}}
        done = subprocess.run([self.binary, "output", "-json"], cwd=code, env=env, capture_output=True, timeout=120, check=False)
        shown = json.loads(done.stdout) if done.returncode == 0 and done.stdout else {}
        outputs = {k: scrub_text(v["value"] if isinstance(v["value"], str) else json.dumps(v["value"]))[:500] for k, v in shown.items() if not v.get("sensitive") and v.get("value") is not None}
        return {"status": "removed" if document["operation"] == "destroy" else "applied", "resources": resources, "outputs": outputs, "error": None}

    def stop(self):
        self.stopping = True
        if self.process: self.process.send_signal(signal.SIGINT)


def version(binary) -> str:
    try: return json.loads(subprocess.run([binary, "version", "-json"], capture_output=True, timeout=30, check=True, env={"CHECKPOINT_DISABLE": "1", "HOME": "/tmp"}).stdout)["terraform_version"]
    except Exception: return ""


def main():
    stop, binary = threading.Event(), os.environ.get("TERRAFORM_BINARY", "terraform")
    cache = Path(tempfile.gettempdir()) / "plugins"; cache.mkdir(exist_ok=True)
    runner, status, found = Runner(get_documents(), get_audit_service(), binary=binary, cache=cache), get_status_store(), version(binary)
    for name in (signal.SIGTERM, signal.SIGINT): signal.signal(name, lambda *_: (stop.set(), runner.stop()))

    def beat():
        while not stop.is_set():
            try: status.beat("provisioner", {"every_seconds": 15, "terraform": found})
            except Exception as error: log.warning("beat_failed type=%s", type(error).__name__)
            Path(tempfile.gettempdir(), "aiops-provisioner-alive").touch(); stop.wait(15)
    threading.Thread(target=beat, daemon=True, name="beat").start()
    while not stop.is_set():
        try:
            runner.recover()
            job = runner.claim()
            if job: runner.work(job); continue
        except Exception as error: log.warning("provisioner_round_failed type=%s", type(error).__name__)
        stop.wait(POLL)


if __name__ == "__main__":
    main()
