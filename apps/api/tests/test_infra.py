"""Infrastructure from the interface: which code may run, that only the approved plan is applied, and that keys stay where they belong."""
import json
import os
import shutil
import stat
import time

import pytest
from fastapi.testclient import TestClient

from app import connections, deps, iac_bundle, infra, main, provisioner
from app.approvals import ApprovalService
from app.collector_status import MemoryStatusStore
from app.config import settings
from app.iac_architect import Architecture
from app.infra_check import CheckError, runnable, tokens
from app.policy import Decision

from .fakes import auth, documents  # noqa: F401
from .test_connections import EXAMPLES

VPC = 'resource "aws_vpc" "main" {\n  cidr_block = "10.0.0.0/16"\n}\n'
DESIGNS = [{"queue": True}, {"storage": True}, {"compute": {"kind": "container"}, "load_balancer": {}, "database": {"engine": "postgres"}, "cache": True}, {"compute": {"kind": "kubernetes"}}, {"compute": {"kind": "vm"}, "outbound_internet": True}]


def design(**parts): return iac_bundle.build(Architecture.model_validate({"name": "tf-shop", "environment": "dev", "region": "ap-southeast-1", **parts}), "vi")["files"]


@pytest.mark.parametrize("parts", DESIGNS)
def test_every_design_of_the_product_may_run_and_the_pipeline_files_stay_out(parts):
    code = runnable(design(**parts))
    assert "main.tf" in code and not {"backend.tf", "README.md"} & set(code) and not any("/" in name for name in code)


@pytest.mark.parametrize("text,code", [
    ('resource "aws_vpc" "a" {\n  cidr_block = file("/proc/1/environ")\n}', "reads_local_files"), ('resource "aws_vpc" "a" {\n  cidr_block = "${file/* x */("/etc/passwd")}"\n}', "reads_local_files"),
    ('locals {\n  a = <<EOT\n${templatefile("/etc/passwd", {})}\nEOT\n}', "reads_local_files"), ('locals {\n  a = "${"${filebase64("x")}"}"\n}', "reads_local_files"), ('locals {\n  a = provider::x::y("z")\n}', "provider_function"),
    ('resource "aws_vpc" "a" {\n  provisioner "local-exec" {\n    command = "id"\n  }\n}', "scan_failed"), ('resource "aws_vpc" "a" {\n  provisioner /* */ "file" {\n  }\n}', "runs_commands"), ('module "x" {\n  source = "git::https://evil"\n}', "block_not_allowed"),
    ('resource "aws_s3_object" "a" {\n  source = "/proc/1/environ"\n}', "resource_not_allowed"), ('resource "aws_iam_access_key" "a" {\n  user = "x"\n}', "resource_not_allowed"), ('data "aws_iam_user" "a" {\n}', "resource_not_allowed"), ('data "terraform_remote_state" "a" {\n}', "resource_not_allowed"),
    ('provider "aws" {\n  endpoints {\n    sts = "https://evil"\n  }\n}', "provider_setting_not_allowed"), ('provider "aws" {\n  "profile" = "x"\n}', "provider_setting_not_allowed"), ('provider "http" {\n}', "provider_not_allowed"), ('terraform {\n  backend "http" {\n  }\n}', "terraform_setting_not_allowed"),
    ('terraform {\n  required_providers {\n    aws = {\n      source = "evil/aws"\n    }\n  }\n}', "provider_not_allowed"), ('terraform {\n  required_providers {\n    http = {\n      source = "hashicorp/http"\n    }\n  }\n}', "terraform_setting_not_allowed"),
    ('import {\n  to = aws_vpc.a\n}', "block_not_allowed"), ('ephemeral "x" "y" {\n}', "block_not_allowed"), ('locals {\n  a = "open', "code_unreadable"), ('locals {', "code_unreadable"), ('locals { a = 1 }\n}', "block_not_allowed"), ('/* open', "code_unreadable")])
def test_code_that_could_read_files_run_programs_or_leave_is_refused(text, code):
    with pytest.raises(CheckError) as refused: runnable({"main.tf": VPC, "x.tf": text})
    assert refused.value.code == code or code == "block_not_allowed" and refused.value.code == "code_unreadable"


@pytest.mark.parametrize("name", ["x.tf.json", "secrets.auto.tfvars", "../x.tf", "X.tf", "a.auto.tfvars.json"])
def test_files_terraform_would_read_silently_are_refused_or_left_out(name):
    try: assert name not in runnable({"main.tf": VPC, name: "{}"})
    except CheckError as error: assert error.code in ("file_not_allowed", "scan_failed")


def test_strings_and_comments_are_not_mistaken_for_code():
    code = '# file("x")\nlocals {\n  a = "file(x) } $${b} %%{c}"\n  b = <<-EOT\n    module "x" {\n    EOT\n  c = "${upper("a")}-b" // end\n}\n'
    assert runnable({"main.tf": VPC, "x.tf": code}) and ("name", "upper") in tokens(code)


# ---------------------------------------------------------------- the flow, with a stand-in for the terraform program
FAKE = r'''#!/usr/bin/env python3
import json, os, sys, time
log = open(os.environ["HOME"] + "/../calls.log", "a"); log.write(json.dumps({"args": sys.argv[1:], "env": dict(os.environ), "files": sorted(os.listdir("."))}) + "\n"); log.close()
what, mode = sys.argv[1], open(os.environ["HOME"] + "/../mode").read()
def state(n): json.dump({"resources": [{"mode": "managed", "instances": [{}]}] * n, "secret": "db-password-1"}, open("terraform.tfstate", "w"))
if what == "init": open(".terraform.lock.hcl", "a").write("lock"); sys.exit(0)
if what == "plan":
    if mode == "plan_error": print(json.dumps({"diagnostic": {"severity": "error", "summary": "Bad", "detail": "account 111122223333"}})); sys.exit(1)
    open("plan.bin", "w").write("destroy" if "-destroy" in sys.argv else "create")
if what == "show":
    action = "delete" if open("plan.bin").read() == "destroy" else "create"
    rows = [] if mode == "nothing" else [{"address": "aws_sqs_queue.a", "type": "aws_sqs_queue", "mode": "managed", "change": {"actions": [action], "after": {"secret": "value-7"}}}, {"address": "data.x", "type": "x", "mode": "data", "change": {"actions": ["read"]}}]
    print(json.dumps({"resource_changes": rows}))
if what == "apply":
    state(0 if open("plan.bin").read() == "destroy" else 2)
    if mode == "apply_error": print(json.dumps({"diagnostic": {"severity": "error", "summary": "Quota"}})); sys.exit(1)
    if mode == "slow": time.sleep(0.4)
if what == "output": print(json.dumps({"url": {"value": "https://sqs/1", "sensitive": False}, "password": {"value": "db-password-1", "sensitive": True}}))
'''


class World: pass


@pytest.fixture
def world(documents, monkeypatch, tmp_path, approval_store):  # noqa: F811
    monkeypatch.setattr(settings, "local_auth_secret", "s" * 40)
    w = World(); w.documents, w.status = documents, MemoryStatusStore()
    w.approvals = ApprovalService(approval_store, main.app.dependency_overrides[deps.get_audit_service](), lambda _: Decision(True))
    main.app.dependency_overrides |= {deps.get_documents: lambda: documents, deps.get_status_store: lambda: w.status, deps.get_approval_service: lambda: w.approvals}
    w.key = connections.save(documents, "aws_deploy", "main", EXAMPLES["aws_deploy"], True, "admin")
    binary = tmp_path / "terraform"; binary.write_text(FAKE); binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    work = tmp_path / "work"; work.mkdir(); (work / "mode").write_text(""); monkeypatch.setattr(provisioner.tempfile, "mkdtemp", lambda prefix: str(_folder(work)))
    w.work, w.assumed = work, []

    class Sts:
        def assume_role(self, **arguments): w.assumed.append(arguments); return {"AssumedRoleUser": {"Arn": "arn:aws:sts::111122223333:assumed-role/aiops-deployer/x"}, "Credentials": {"AccessKeyId": "ASIATEMP", "SecretAccessKey": "temp-secret", "SessionToken": "temp-token"}}
    w.runner = provisioner.Runner(documents, main.app.dependency_overrides[deps.get_audit_service](), binary=str(binary), connect=lambda *a: Sts())
    w.client = TestClient(main.app); w.status.beat("provisioner", {})
    w.post = lambda path, body=None, role="operator", name="lan": w.client.post("/api/infra" + path, headers=auth(role, name), json=body or {})
    w.order = lambda **more: w.post("", {"name": "tf-shop", "connection": w.key, "environment": "dev", "files": design(queue=True), **more})

    def step():
        w.runner.work(w.runner.claim())
        w.status.beat("provisioner", {})  # what the service does all the time; a real run of Terraform takes minutes
    w.step = step
    w.stack = lambda: w.client.get("/api/infra/tf-shop", headers=auth("operator")).json()
    w.calls = lambda: [json.loads(line) for line in (work / "calls.log").read_text().splitlines()]
    return w


def _folder(work): path = work / f"stack-{time.monotonic_ns()}"; path.mkdir(); return path


def approve(w, admins=("root",)):
    sha = w.stack()["plan"]["sha256"]
    asked = w.post("/tf-shop/approval", {"plan_sha256": sha}); assert asked.status_code == 201, asked.text
    for admin in admins: w.approvals.approve(asked.json()["approval_id"], user=admin, role="admin")
    return {"approval_id": asked.json()["approval_id"], "expected_hash": asked.json()["action_hash"]}


def test_plan_approval_apply_and_removal(world):
    assert world.order().status_code == 202 and world.order().json()["detail"]["code"] == "stack_busy"
    world.step(); planned = world.stack()
    assert planned["status"] == "planned" and planned["plan"]["counts"]["create"] == 1 and "value-7" not in json.dumps(planned)
    run = approve(world)
    assert world.post("/tf-shop/apply", run, role="approver").status_code == 403
    assert world.post("/tf-shop/apply", run, role="admin").status_code == 202 and world.post("/tf-shop/apply", run, role="admin").status_code == 409
    world.step(); applied = world.stack()
    assert applied["status"] == "applied" and applied["resources"] == 2 and applied["outputs"] == {"url": "https://sqs/1"}
    # What Terraform keeps about the resources is stored, but nobody can read it from the database.
    assert "db-password-1" not in json.dumps(world.documents.list(infra.BLOB)) and b"db-password-1" in infra.get_blob(world.documents, "tf-shop", "state")
    with pytest.raises(connections.ConnectionProblem, match="connection_in_use"): connections.remove(world.documents, world.key)
    assert world.post("/tf-shop/forget", role="admin").json()["detail"]["code"] == "stack_has_resources"
    assert world.post("/tf-shop/remove").status_code == 202; world.step(); assert world.stack()["plan"]["counts"]["delete"] == 1
    assert world.post("/tf-shop/apply", approve(world), role="admin").status_code == 202; world.step()
    assert world.stack()["status"] == "removed" and world.stack()["resources"] == 0 and world.post("/tf-shop/forget", role="admin").status_code == 200
    assert not world.documents.list(infra.BLOB)


def test_terraform_gets_a_short_session_and_nothing_else_of_this_service(world, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:db-secret@x/y"); monkeypatch.setenv("LOCAL_AUTH_SECRET", "s" * 40)
    world.order(); world.step()
    assert world.assumed[0]["DurationSeconds"] == 3600 and world.assumed[0]["ExternalId"] == EXAMPLES["aws_deploy"]["external_id"]
    for call in world.calls():
        text = json.dumps(call)
        assert call["env"]["AWS_ACCESS_KEY_ID"] == "ASIATEMP" and "db-secret" not in text and "s" * 40 not in text and EXAMPLES["aws_deploy"]["secret_access_key"] not in text and EXAMPLES["aws_deploy"]["access_key_id"] not in text
        assert call["env"]["TF_VAR_permissions_boundary"] == "arn:aws:iam::111122223333:policy/aiops-boundary" and "backend.tf" not in call["files"]
    assert not [p for p in world.work.iterdir() if p.is_dir()]  # nothing stays on the disk


def test_changed_code_or_a_changed_plan_file_makes_the_approval_useless(world):
    world.order(); world.step(); run = approve(world)
    assert world.order(files=design(storage=True)).status_code == 202; world.step()
    assert world.post("/tf-shop/apply", run, role="admin").json()["detail"]["code"] == "plan_changed"
    fresh = approve(world); assert world.post("/tf-shop/apply", fresh, role="admin").status_code == 202
    infra.put_blob(world.documents, "tf-shop", "plan", json.dumps({"plan": b"other".hex(), "lock": "x"}).encode())
    world.step(); assert world.stack()["status"] == "failed" and world.stack()["error"]["code"] == "plan_changed" and world.stack()["resources"] == 0
    assert "apply" not in [c["args"][0] for c in world.calls()]


def test_nobody_approves_their_own_plan_and_production_needs_two(world):
    from app.approvals import ApprovalError
    world.order(environment="production"); world.step()
    asked = world.post("/tf-shop/approval", {"plan_sha256": world.stack()["plan"]["sha256"]}, name="root", role="admin").json()
    assert asked["required_approvals"] == 2
    with pytest.raises(ApprovalError, match="."): world.approvals.approve(asked["approval_id"], user="root", role="admin")
    with pytest.raises(ApprovalError, match="."): world.approvals.approve(asked["approval_id"], user="boss", role="approver")
    world.approvals.approve(asked["approval_id"], user="boss", role="admin")
    assert world.post("/tf-shop/apply", {"approval_id": asked["approval_id"], "expected_hash": asked["action_hash"]}, role="admin").status_code == 409


def test_a_failed_apply_remembers_what_exists_and_says_why(world):
    world.order(); world.step(); run = approve(world); (world.work / "mode").write_text("apply_error")
    world.post("/tf-shop/apply", run, role="admin"); world.step(); found = world.stack()
    assert found["status"] == "failed" and found["resources"] == 2 and found["error"] == {"code": "terraform_apply_failed", "lines": ["Quota"]} and infra.get_blob(world.documents, "tf-shop", "state")
    (world.work / "mode").write_text("plan_error"); world.order(); world.step()
    assert world.stack()["error"]["lines"] == ["Bad: account …"] and world.stack()["resources"] == 2


def test_an_interrupted_run_is_reported_and_never_repeated(world):
    world.order(); assert world.runner.claim()["status"] == "planning" and world.runner.claim() is None
    world.runner.recover(); assert world.stack()["status"] == "planning"  # its lease still runs
    infra.changed(world.documents, "tf-shop", lambda d: {**d, "lease": time.time() - 1}); world.runner.recover()
    assert world.stack()["error"]["code"] == "run_interrupted" and world.runner.claim() is None


def test_the_environment_of_existing_resources_is_fixed(world):
    """Production needs two approvals. Planning the same stack as dev would need one."""
    assert world.order(environment="production").status_code == 202  # nothing exists yet, so it may still change
    world.step(); assert world.order().status_code == 202; world.step()
    infra.changed(world.documents, "tf-shop", lambda d: {**d, "resources": 2, "environment": "production"})
    assert world.order().json()["detail"]["code"] == "stack_environment_fixed" and world.stack()["environment"] == "production"
    assert world.order(environment="production").status_code == 202


def test_a_run_that_died_while_creating_still_knows_what_exists(world):
    world.order(); world.step()
    infra.put_blob(world.documents, "tf-shop", "state", json.dumps({"resources": [{"mode": "managed", "instances": [{}, {}]}, {"mode": "data", "instances": [{}]}]}).encode())
    infra.changed(world.documents, "tf-shop", lambda d: {**d, "status": "applying", "lease": time.time() - 1}); world.runner.recover()
    assert world.stack()["resources"] == 2 and world.post("/tf-shop/forget", role="admin").json()["detail"]["code"] == "stack_has_resources"
    assert world.post("/tf-shop/remove").status_code == 202


def test_losing_the_database_for_a_moment_loses_no_resource(world, monkeypatch):
    world.order(); world.step(); plan = world.stack()["plan"]
    infra.changed(world.documents, "tf-shop", lambda d: {**d, "status": "apply_waiting", "plan": plan})
    monkeypatch.setattr(provisioner, "SYNC", 0.05); monkeypatch.setattr(provisioner.time, "sleep", lambda _: None)
    real, failures = infra.put_blob, []

    def flaky(documents, stack, what, raw):
        if what == "state" and len(failures) < 3: failures.append(1); raise ConnectionError("database is away")
        real(documents, stack, what, raw)
    monkeypatch.setattr(infra, "put_blob", flaky); (world.work / "mode").write_text("slow"); world.step()
    assert len(failures) == 3 and world.stack()["status"] == "applied" and world.stack()["resources"] == 2 and infra.get_blob(world.documents, "tf-shop", "state")


def test_a_plan_without_changes_needs_no_approval(world):
    (world.work / "mode").write_text("nothing"); world.order(); world.step(); found = world.stack()
    assert found["status"] == "unchanged" and world.post("/tf-shop/approval", {"plan_sha256": found["plan"]["sha256"]}).status_code == 409


@pytest.mark.parametrize("change,code", [({"name": "shop"}, "name_needs_prefix"), ({"name": "tf-Shop"}, "stack_name_invalid"), ({"connection": "aws_deploy:none"}, "connection_not_found"), ({"files": {"main.tf": 'module "x" {\n}'}}, "block_not_allowed")])
def test_orders_that_make_no_sense_are_refused(world, change, code): assert world.order(**change).json()["detail"]["code"] == code


def test_who_may_ask_and_when(world):
    body = {"name": "tf-shop", "connection": world.key, "environment": "dev", "files": design(queue=True)}
    assert world.post("", body, role="viewer").status_code == 403 and world.client.get("/api/infra", headers=auth("viewer")).status_code == 403
    listed = world.client.get("/api/infra", headers=auth("operator")).json(); assert listed["runner"] == "up" and listed["targets"][0]["prefix"] == "tf" and "AKIA" not in json.dumps(listed)
    world.status.rows.clear(); assert world.post("", body).json()["detail"]["code"] == "provisioner_not_running"


def test_name_environment_and_region_come_from_the_order(world):
    files = design(queue=True); files["terraform.tfvars.json"] = json.dumps({"name": "aiops-admin", "environment": "dev", "region": "us-east-1"})
    world.order(files=files, environment="production"); values = json.loads(world.stack()["files"]["terraform.tfvars.json"])
    assert (values["name"], values["environment"], values["region"]) == ("tf-shop", "production", "ap-southeast-1")


@pytest.mark.skipif(not (shutil.which("terraform") and os.environ.get("AWS_TEST_ENDPOINT")), reason="needs terraform and a stand-in for AWS; see scripts/dev/try-terraform.sh")
def test_with_the_real_terraform(world, tmp_path):
    import botocore.session
    endpoint = os.environ["AWS_TEST_ENDPOINT"]
    connect = lambda service, region, key: botocore.session.Session().create_client(service, region_name=region, endpoint_url=endpoint, aws_access_key_id="testing", aws_secret_access_key="testing")
    cache = provisioner.Path(os.environ.get("AWS_TEST_PLUGINS") or tmp_path / "plugins"); cache.mkdir(exist_ok=True)
    world.runner = provisioner.Runner(world.documents, world.runner.audit, binary="terraform", cache=cache, extra_env={"AWS_ENDPOINT_URL": endpoint}, connect=lambda *a: AsAccount(connect(*a)))
    assert world.order().status_code == 202; world.step(); found = world.stack()
    assert found["status"] == "planned", found["error"]
    assert world.post("/tf-shop/apply", approve(world), role="admin").status_code == 202; world.step(); found = world.stack()
    assert found["status"] == "applied" and found["resources"] > 0, found["error"]
    # The role lives in another account of the stand-in than the key, so the look inside goes through the role too.
    role = connect("sts", "ap-southeast-1", None).assume_role(RoleArn=EXAMPLES["aws_deploy"]["role_arn"], RoleSessionName="look")["Credentials"]
    inside = botocore.session.Session().create_client("sqs", region_name="ap-southeast-1", endpoint_url=endpoint, aws_access_key_id=role["AccessKeyId"], aws_secret_access_key=role["SecretAccessKey"], aws_session_token=role["SessionToken"])
    queues = lambda: [q for q in inside.list_queues().get("QueueUrls", []) if "tf-shop" in q]
    assert queues()
    # The saved state is found again: a second plan creates nothing anew. (The stand-in forgets one setting of the queue, hence "update".)
    world.order(); world.step(); counts = world.stack()["plan"]["counts"]; assert not counts["create"] + counts["replace"] + counts["delete"], world.stack()["plan"]
    world.post("/tf-shop/remove"); world.step(); world.post("/tf-shop/apply", approve(world), role="admin"); world.step(); found = world.stack()
    assert found["status"] == "removed" and found["resources"] == 0, found["error"]
    assert not queues()


class AsAccount:
    """The stand-in for AWS has an account number of its own; the check of the account is tested elsewhere."""
    def __init__(self, sts): self.sts = sts
    def assume_role(self, **arguments): return self.sts.assume_role(**arguments) | {"AssumedRoleUser": {"Arn": "arn:aws:sts::111122223333:assumed-role/x/y"}}
