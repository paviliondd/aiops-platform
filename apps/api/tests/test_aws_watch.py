"""Reading an AWS account: only the listed operations, silence is never good news, and what is broken becomes an incident."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from app import aws_watch, suspects
from app.audit import AuditService, InMemoryAuditStore
from app.config import settings
from app.incidents import IncidentService
from botocore.exceptions import ClientError, EndpointConnectionError

from .fakes import api, auth, documents, telemetry
from .test_clusters import config, incident_store

T = datetime(2026, 12, 28, 10, tzinfo=timezone.utc)
R = "ap-southeast-1"
RAW = {"id": "prod", "account_id": "111122223333", "regions": [R], "role_arn": "arn:aws:iam::111122223333:role/aiops-reader"}
ACCOUNT = aws_watch.AwsAccount(**RAW)
NODE = {"InstanceId": "i-0aaa", "State": {"Name": "running"}, "InstanceType": "m7g.large", "PublicIpAddress": "203.0.113.7", "SecurityGroups": [{"GroupId": "sg-1"}], "Placement": {"AvailabilityZone": R + "a"},
        "Tags": [{"Key": "Name", "Value": "worker-1"}, {"Key": "kubernetes.io/cluster/shop", "Value": "owned"}]}
OPEN = {"GroupId": "sg-1", "IpPermissions": [{"IpProtocol": "tcp", "FromPort": 20, "ToPort": 30, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}]}


class Cloud:
    """Answers like AWS. answers: operation -> document, or an exception to raise."""

    def __init__(self, **answers): self.answers, self.asked = answers, []

    def __call__(self, service, region, credentials):
        cloud = self

        class Client:
            def __getattr__(self, operation):
                def call(**arguments):
                    cloud.asked.append((service, operation, arguments, credentials))
                    if operation == "assume_role" and operation not in cloud.answers:
                        return {"AssumedRoleUser": {"Arn": "arn:aws:sts::111122223333:assumed-role/aiops-reader/aiops-reader"}, "Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}}
                    answer = cloud.answers.get(operation, {})
                    if isinstance(answer, Exception): raise answer
                    return answer(arguments) if callable(answer) else answer
                return call
        return Client()


def denied(code="AccessDenied"): return ClientError({"Error": {"Code": code, "Message": "arn:aws:iam::111122223333:user/secret-name is not allowed"}}, "x")


def read(cloud, previous=None, now=T, account=ACCOUNT, env=None):
    return aws_watch.collect(aws_watch.Reader(account, env={"AWS_ACCESS_KEY_ID": "x"} if env is None else env, connect=cloud), previous, now)


def rules(document): return {(f["rule"], f["resource"]) for f in document["findings"]}


@pytest.mark.parametrize("change", [{"account_id": "1"}, {"regions": ["evil.example.com"]}, {"regions": [R, R]}, {"role_arn": "arn:aws:iam::999999999999:role/x"}, {"access_key": "AKIA"}, {"id": "Bad Id"}])
def test_a_wrong_account_is_refused_before_anything_is_asked(change):
    with pytest.raises(ValueError): aws_watch.load_accounts(json.dumps([RAW | change]))
    with pytest.raises(ValueError): aws_watch.load_accounts(json.dumps([RAW, RAW]))


def test_the_session_may_never_do_more_than_the_listed_reads():
    cloud = Cloud(); read(cloud)
    request = cloud.asked[0][2]
    allowed = json.loads(request["Policy"])["Statement"][0]["Action"]
    assert request["DurationSeconds"] == 900 and len(request["Policy"]) < 2048
    assert all(a.split(":")[1].startswith(("Describe", "List", "Lookup")) for a in allowed)
    assert cloud.asked[0][3] is None and all(a[3]["SessionToken"] == "c" for a in cloud.asked[1:])
    with pytest.raises(aws_watch.AwsError, match="aws_not_allowed"): aws_watch.Reader(ACCOUNT, connect=cloud).read("ec2", R, "TerminateInstances")


def test_without_an_identity_nothing_is_asked_and_the_external_id_is_sent():
    cloud = Cloud(); document, _ = read(cloud, env={})
    assert document["error"] == "aws_identity_missing" and cloud.asked == []
    account = aws_watch.AwsAccount(**RAW, external_id_env="AWS_EXTERNAL_ID")
    assert read(cloud, account=account)[0]["error"] == "aws_identity_missing"
    read(cloud, account=account, env={"AWS_ACCESS_KEY_ID": "x", "AWS_EXTERNAL_ID": "shared"})
    assert cloud.asked[0][2]["ExternalId"] == "shared"


def test_a_session_of_another_account_is_refused():
    other = {"AssumedRoleUser": {"Arn": "arn:aws:sts::999999999999:assumed-role/x/y"}, "Credentials": {}}
    assert read(Cloud(assume_role=other))[0]["error"] == "aws_wrong_account"


def test_problems_are_found_and_healthy_things_stay_quiet():
    cloud = Cloud(
        describe_instances={"Reservations": [{"Instances": [NODE, {**NODE, "InstanceId": "i-0bbb", "PublicIpAddress": None}, {**NODE, "InstanceId": "i-gone", "State": {"Name": "terminated"}}]}]},
        describe_instance_status={"InstanceStatuses": [{"InstanceId": "i-0aaa", "SystemStatus": {"Status": "impaired"}, "InstanceStatus": {"Status": "ok"}, "Events": [
            {"Code": "system-reboot", "Description": "reboot", "NotBefore": T + timedelta(days=2)}, {"Code": "system-reboot", "Description": "[Completed] reboot", "NotBefore": T}]}]},
        describe_security_groups={"SecurityGroups": [OPEN]},
        describe_volumes={"Volumes": [{"VolumeId": "vol-old", "State": "available", "Size": 100, "CreateTime": T - timedelta(days=30)}, {"VolumeId": "vol-new", "State": "available", "Size": 1, "CreateTime": T}]},
        describe_db_instances={"DBInstances": [{"DBInstanceIdentifier": "orders", "DBInstanceStatus": "storage-full", "Engine": "postgres", "EngineVersion": "16.4", "BackupRetentionPeriod": 0},
                                               {"DBInstanceIdentifier": "good", "DBInstanceStatus": "backing-up", "BackupRetentionPeriod": 7}]},
        describe_load_balancers={"LoadBalancers": [{"LoadBalancerArn": "lb", "LoadBalancerName": "web", "State": {"Code": "active"}, "Scheme": "internet-facing"}]},
        describe_target_groups={"TargetGroups": [{"TargetGroupArn": n, "TargetGroupName": n, "LoadBalancerArns": arns} for n, arns in (("dead", ["lb"]), ("half", ["lb"]), ("unused", []))]},
        describe_target_health=lambda a: {"TargetHealthDescriptions": [{"Target": {"Id": "i-0aaa"}, "TargetHealth": {"State": s}} for s in {"dead": ["unhealthy"], "half": ["healthy", "unhealthy"], "unused": ["unhealthy"]}[a["TargetGroupArn"]]]},
        list_clusters={"clusters": ["shop"]}, describe_cluster={"cluster": {"status": "ACTIVE", "version": "9.99", "resourcesVpcConfig": {"endpointPublicAccess": True, "publicAccessCidrs": ["0.0.0.0/0"]}}},
        list_nodegroups={"nodegroups": ["main"]}, describe_nodegroup={"nodegroup": {"status": "DEGRADED", "health": {"issues": [{"code": "AsgInstanceLaunchFailures"}]}}},
        describe_alarms={"MetricAlarms": [{"AlarmName": "cpu", "StateValue": "ALARM", "Namespace": "AWS/EC2", "MetricName": "CPUUtilization"}, {"AlarmName": "fine", "StateValue": "OK"}]},
        list_certificates={"CertificateSummaryList": [{"CertificateArn": "arn:x/c1", "DomainName": "shop.example.com", "InUse": True, "NotAfter": T + timedelta(days=5)}, {"CertificateArn": "arn:x/c2", "InUse": False, "NotAfter": T}]})
    document, _ = read(cloud)
    assert document["error"] is None and {k: v for k, v in document["coverage"].items() if v != "available"} == {}
    assert rules(document) == {("machine_check_failed", "i-0aaa"), ("machine_maintenance", "i-0aaa"), ("open_to_internet", "i-0aaa"), ("volume_unused", "vol-old"), ("database_down", "orders"), ("database_no_backup", "orders"),
                               ("targets_all_down", "dead"), ("targets_some_down", "half"), ("cluster_public", "shop"), ("nodes_unhealthy", "shop/main"), ("alarm_on", "cpu"), ("certificate_ending", "c1")}
    assert {r["id"] for r in document["resources"]} >= {"i-0aaa", "i-0bbb"} and "i-gone" not in {r["id"] for r in document["resources"]}
    assert len({f["id"] for f in document["findings"]}) == len(document["findings"])


def test_every_page_of_a_list_is_read():
    pages = lambda a: {"Volumes": [{"VolumeId": "b" if a.get("NextToken") else "a", "State": "in-use"}], **({} if a.get("NextToken") else {"NextToken": "more"})}  # noqa: E731
    assert [r["id"] for r in read(Cloud(describe_volumes=pages))[0]["resources"]] == ["a", "b"]


def test_a_part_that_does_not_answer_is_unread_and_keeps_what_was_known_for_a_day():
    broken = {"DBInstances": [{"DBInstanceIdentifier": "orders", "DBInstanceStatus": "failed"}]}
    first, _ = read(Cloud(describe_db_instances=broken))
    second, _ = read(Cloud(describe_db_instances=denied()), first, T + timedelta(hours=1))
    assert second["coverage"][f"{R}/databases"] == "aws_access_denied" and second["coverage"][f"{R}/alarms"] == "available"
    assert ("database_down", "orders") in rules(second) and second["findings"][0]["stale_since"] == first["read_at"]
    assert "secret-name" not in json.dumps(second)
    third, _ = read(Cloud(describe_db_instances=denied()), second, T + timedelta(hours=26))
    assert third["resources"] == [] and third["findings"] == []
    healthy, _ = read(Cloud(describe_db_instances={"DBInstances": []}), first, T + timedelta(hours=1))
    assert healthy["findings"] == []


@pytest.mark.parametrize("problem,code", [(denied("Throttling"), "aws_throttled"), (denied("Other"), "aws_request_failed"), (EndpointConnectionError(endpoint_url="https://x"), "aws_unreachable"), ({"DBInstances": [{}]}, "aws_unexpected_answer")])
def test_each_failure_has_its_own_code(problem, code):
    assert read(Cloud(describe_db_instances=problem))[0]["coverage"][f"{R}/databases"] == code


def test_changes_name_who_and_what_but_never_the_event_body():
    event = {"EventId": "e1", "EventSource": "ec2.amazonaws.com", "EventName": "RebootInstances", "EventTime": T - timedelta(minutes=5), "Username": "deploy", "Resources": [{"ResourceName": "vpc-1"}, {"ResourceName": "i-0aaa"}],
             "CloudTrailEvent": '{"requestParameters": {"password": "hunter2-secret"}}'}
    cloud = Cloud(lookup_events={"Events": [event, {**event, "EventId": "e2", "EventSource": "kms.amazonaws.com"}]})
    document, changes = read(cloud)
    assert [(c["workload"], c["by"], c["details"][0]["after"]) for c in changes] == [("ec2/i-0aaa", "deploy", "RebootInstances")]
    assert "hunter2" not in json.dumps([document, changes], default=str)
    read(cloud, document, T + timedelta(minutes=10))
    assert cloud.asked[-1][2]["StartTime"] == T - timedelta(minutes=20)


def test_broken_things_become_incidents_and_only_the_machine_under_an_incident_is_suspected(documents, telemetry, incident_store):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    event = {"EventId": "e1", "EventSource": "ec2.amazonaws.com", "EventName": "RebootInstances", "EventTime": now - timedelta(minutes=5), "Resources": [{"ResourceName": "i-0aaa"}]}
    cloud = Cloud(lookup_events={"Events": [event, {**event, "EventId": "e2", "Resources": [{"ResourceName": "i-0ccc"}]}]}, describe_db_instances={"DBInstances": [{"DBInstanceIdentifier": "orders", "DBInstanceStatus": "failed", "BackupRetentionPeriod": 0}]})
    service = IncidentService(incident_store, AuditService(InMemoryAuditStore()))
    totals = aws_watch.scan([ACCOUNT], documents, telemetry, service, now=now, reader_factory=lambda a, t: aws_watch.Reader(a, t, {"AWS_ACCESS_KEY_ID": "x"}, cloud))
    assert (totals["incidents"], totals["findings"], totals["failed"]) == (1, 2, [])
    opened = next(r for r in incident_store.list() if r["namespace"] == "aws")
    assert opened["workload"] == {"kind": "rds", "name": "prod:orders"}
    documents.put("resources", "local", {"at": now.isoformat(), "nodes": [{"name": "worker-1", "instance": "i-0aaa"}]})
    documents.put("inventory", "local/shop", {"cluster_id": "local", "namespace": "shop", "at": now.isoformat(), "services": [], "workloads": [{"kind": "Deployment", "name": "web", "calls": [], "configs": [], "pods": [{"name": "web-1", "node": "worker-1"}]}]})
    row = {"id": "x", "cluster_id": "local", "namespace": "shop", "workload": {"kind": "Deployment", "name": "web"}, "first_seen": now.isoformat(), "diagnosis": {"findings": []}}
    everyone, shop_only = {"local": {"shop"}, "external": {"aws"}}, {"local": {"shop"}}
    found = suspects.of_incident(row, everyone, telemetry, [documents.get("inventory", "local/shop")], documents=documents)
    assert [(c["workload"], c["relation"], c["confidence"]) for c in found] == [("ec2/i-0aaa", "machine", "likely")]
    assert suspects.of_incident(row, shop_only, telemetry, [documents.get("inventory", "local/shop")], documents=documents) == []


def test_the_page_needs_access_to_every_cluster(tmp_path, monkeypatch):
    from app.incidents import MemoryIncidentStore
    monkeypatch.setattr(settings, "aws_accounts", json.dumps([RAW]))
    cfg = config(tmp_path).model_copy(update={"id": "hidden", "subjects": ["someone-else"]})
    client = api(cfg, MemoryIncidentStore())
    seen = client.get("/api/aws", headers=auth("admin"))
    assert seen.status_code == 200 and seen.json()["items"][0]["at"] is None and "ec2:DescribeInstances" in seen.json()["policy"]["Statement"][0]["Action"]
    for path in ("/api/aws", "/api/aws/changes"):
        assert client.get(path).status_code == 401 and client.get(path, headers=auth("viewer")).json()["detail"]["code"] == "aws_needs_every_cluster"


def test_the_documented_permission_is_the_one_the_code_uses():
    text = (Path(__file__).resolve().parents[3] / "docs/AWS.md").read_text()
    assert json.loads(text.split("```json\n", 1)[1].split("```", 1)[0]) == aws_watch.policy()


def test_an_incident_outlives_a_slow_reading_schedule(documents, telemetry, incident_store, monkeypatch):
    monkeypatch.setattr(settings, "aws_scan_seconds", 7200)
    document, _ = read(Cloud(describe_db_instances={"DBInstances": [{"DBInstanceIdentifier": "orders", "DBInstanceStatus": "storage-full"}]}))
    aws_watch.open_incidents(document, IncidentService(incident_store, AuditService(InMemoryAuditStore())), T)
    assert datetime.fromisoformat(incident_store.active()[0]["held_until"]) == T + timedelta(hours=6)
