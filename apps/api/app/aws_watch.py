"""What runs in an AWS account next to the cluster: machines, load balancers, databases, EKS, alarms, certificates and who changed them.

Read only, three times over: the code calls nothing but the operations in ACTIONS, every session carries a policy with exactly
those operations, and the role in the account should allow no more. Contents are never read: no user data, no secrets, no logs,
no request parameters of audit events. A part that cannot be read is written down as unread and its rules give no answer.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiops_actions import content_hash
from aiops_scrubber import scrub_text
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .clusters import EXTERNAL, LABEL
from .config import settings
from .foresight import END_OF_LIFE
from .incident_history import _time
from .incidents import EARLY, new_incident
from .runtime_env import ENV
from .workloads import workload_key

KIND, SOURCE = "aws", "aws"
log = logging.getLogger(__name__)
ACTIONS = {"ec2": ("DescribeInstances", "DescribeInstanceStatus", "DescribeSecurityGroups", "DescribeVolumes"), "eks": ("ListClusters", "DescribeCluster", "ListNodegroups", "DescribeNodegroup"),
           "rds": ("DescribeDBInstances",), "elasticloadbalancing": ("DescribeLoadBalancers", "DescribeTargetGroups", "DescribeTargetHealth"), "cloudwatch": ("DescribeAlarms",),
           "acm": ("ListCertificates",), "cloudtrail": ("LookupEvents",)}
PARTS = ("instances", "volumes", "firewalls", "databases", "load_balancers", "kubernetes", "alarms", "certificates", "changes")
CALLS, PAGES, MOST = 400, 20, 2000          # per account and round; pages per list; stored resources
HOLD = timedelta(minutes=45)
DENIED = {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "AuthFailure", "UnrecognizedClientException", "InvalidClientTokenId", "ExpiredToken", "ExpiredTokenException"}
KEY_REFUSED = {"InvalidClientTokenId", "UnrecognizedClientException", "SignatureDoesNotMatch", "AuthFailure", "ExpiredToken", "ExpiredTokenException"}
SENSITIVE = {22: "SSH", 3389: "RDP", 3306: "MySQL", 5432: "PostgreSQL", 1433: "SQL Server", 6379: "Redis", 27017: "MongoDB", 9200: "Elasticsearch", 11211: "Memcached", 2375: "Docker", 10250: "kubelet"}
CHANGE_SOURCES = {"ec2", "rds", "eks", "elasticloadbalancing", "autoscaling", "acm", "cloudformation"}
IDENTITY = ("AWS_ACCESS_KEY_ID", "AWS_WEB_IDENTITY_TOKEN_FILE", "AWS_CONTAINER_CREDENTIALS_FULL_URI")  # an access key, IRSA or EKS Pod Identity; never the node's own role
KEY_TYPES = ["RSA_1024", "RSA_2048", "RSA_3072", "RSA_4096", "EC_prime256v1", "EC_secp384r1", "EC_secp521r1"]  # without this ACM names only RSA_2048 ones
RDS_BROKEN = {"failed", "storage-full", "incompatible-network", "incompatible-parameters", "incompatible-restore", "incompatible-option-group", "restore-error", "inaccessible-encryption-credentials"}


class AwsError(Exception):
    """A stable code. Never carries what AWS answered."""
    def __init__(self, code): self.code = code; super().__init__(code)


class AwsAccount(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=LABEL)
    account_id: str = Field(pattern=r"^\d{12}$")
    regions: list[str] = Field(min_length=1, max_length=10)
    role_arn: str = Field(pattern=r"^arn:aws(-cn|-us-gov)?:iam::\d{12}:role/[A-Za-z0-9/_+=,.@-]{1,128}$")
    external_id_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    # The key of this account alone. Without these two the identity of the pod is used.
    access_key_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    secret_key_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{1,63}$")

    @field_validator("regions")
    @classmethod
    def real_regions(cls, value):
        if any(not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-\d", r) for r in value) or len(set(value)) != len(value): raise ValueError("invalid region")
        return value


def load_accounts(raw) -> list[AwsAccount]:
    found = [AwsAccount.model_validate(item) for item in json.loads(raw)]
    if len({a.id for a in found}) != len(found) or len(found) > 20: raise ValueError("duplicate or too many AWS accounts")
    if any(a.role_arn.split(":")[4] != a.account_id for a in found): raise ValueError("the role belongs to another account")
    return found


def policy() -> dict:
    """The permission the role needs, and the most a session may ever use."""
    return {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": [f"{service}:{name}" for service, names in ACTIONS.items() for name in names], "Resource": "*"}]}


def sign_in_refused(code):
    """Why AWS did not hand out the role. It never says which part of the agreement is missing, only that it refuses."""
    return "aws_key_refused" if code in KEY_REFUSED else "aws_role_refused" if code in ("AccessDenied", "AccessDeniedException") else "aws_throttled" if "Throttl" in code else "aws_request_failed"


def _snake(name): return re.sub(r"(?<!^)(?=[A-Z][a-z])|(?<=[a-z])(?=[A-Z])", "_", name).lower()


class Reader:
    """Short-lived access to one account. connect(service, region, credentials) returns a botocore client; tests pass their own."""

    def __init__(self, account, token_file="", env=None, connect=None):
        self.account, self.token_file, self.env, self.calls, self.credentials, self.clients = account, token_file, ENV if env is None else env, 0, None, {}
        self.connect = connect or self._connect

    @staticmethod
    def _connect(service, region, credentials):
        import botocore.session
        from botocore.config import Config
        return botocore.session.Session().create_client(service, region_name=region, config=Config(connect_timeout=5, read_timeout=15, retries={"max_attempts": 2}, user_agent_extra="aiops"),
            **({"aws_access_key_id": credentials["AccessKeyId"], "aws_secret_access_key": credentials["SecretAccessKey"], "aws_session_token": credentials["SessionToken"]} if credentials else {}))

    def open(self):
        """Exchange the pod's identity, or an access key that may do nothing else, for a session of fifteen minutes."""
        account = self.account
        request = {"RoleArn": account.role_arn, "RoleSessionName": "aiops-reader", "DurationSeconds": 900, "Policy": json.dumps(policy(), separators=(",", ":"))}
        key = {"AccessKeyId": self.env.get(account.access_key_env or "", ""), "SecretAccessKey": self.env.get(account.secret_key_env or "", ""), "SessionToken": None} if account.access_key_env else None
        sts = self.connect("sts", account.regions[0], key)
        if self.token_file and key is None:
            try: token = Path(self.token_file).read_text(encoding="ascii").strip()
            except (OSError, UnicodeError): raise AwsError("aws_identity_missing") from None
            answer = self._ask(lambda: sts.assume_role_with_web_identity(**request, WebIdentityToken=token), sign_in_refused)
        else:
            if not (key["AccessKeyId"] and key["SecretAccessKey"] if key else any(self.env.get(name) for name in IDENTITY)): raise AwsError("aws_identity_missing")
            external = self.env.get(account.external_id_env or "", "")
            if account.external_id_env and not external: raise AwsError("aws_identity_missing")
            answer = self._ask(lambda: sts.assume_role(**request, **({"ExternalId": external} if external else {})), sign_in_refused)
        if answer["AssumedRoleUser"]["Arn"].split(":")[4] != account.account_id: raise AwsError("aws_wrong_account")
        self.credentials = answer["Credentials"]
        return self

    def _ask(self, call, explain=None):
        from botocore.exceptions import BotoCoreError, ClientError
        self.calls += 1
        if self.calls > CALLS: raise AwsError("aws_call_limit")
        try: return call()
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code", "")
            if explain: raise AwsError(explain(code)) from None
            raise AwsError("aws_access_denied" if code in DENIED else "aws_throttled" if "Throttl" in code or code == "RequestLimitExceeded" else "aws_request_failed") from None
        except BotoCoreError: raise AwsError("aws_unreachable") from None

    def read(self, service, region, action, key=None, **arguments):
        """One operation. With key, every page of that list."""
        iam = {"elbv2": "elasticloadbalancing"}.get(service, service)
        if action not in ACTIONS[iam]: raise AwsError("aws_not_allowed")
        client = self.clients.get((service, region)) or self.clients.setdefault((service, region), self.connect(service, region, self.credentials))
        operation = getattr(client, _snake(action).replace("d_b_", "db_"))
        if key is None: return self._ask(lambda: operation(**arguments))
        rows, more = [], {}
        for _ in range(PAGES):
            page = self._ask(lambda: operation(**arguments, **more)); rows += page.get(key) or []
            more = next(({send: page[got]} for got, send in (("NextToken", "NextToken"), ("nextToken", "nextToken"), ("NextMarker", "Marker"), ("Marker", "Marker")) if page.get(got)), None)
            if not more: break
        return rows


def _part(work):
    """(result, code). An answer that looks different than expected spoils its own part only."""
    try: return work(), "available"
    except AwsError as error: return None, error.code
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        log.warning("aws_unexpected_answer type=%s line=%s", type(error).__name__, error.__traceback__.tb_next.tb_next.tb_lineno if error.__traceback__.tb_next and error.__traceback__.tb_next.tb_next else 0)
        return None, "aws_unexpected_answer"


def _name(row, fallback):
    return scrub_text(next((t.get("Value", "") for t in row.get("Tags") or [] if t.get("Key") == "Name" and t.get("Value")), fallback))[:200]


def _resource(kind, key, region, name, state, links=(), **facts): return {"type": kind, "id": key, "region": region, "name": name, "state": state, "links": sorted(set(links)), "facts": facts}


def _iso(value): return value.isoformat() if isinstance(value, datetime) else value


def _finding(rule, level, resource, breaks=False, **facts):
    """breaks: something does not work now, so it becomes an incident. The rest is advice."""
    return {"rule": rule, "level": level, "type": resource["type"], "resource": resource["id"], "name": resource["name"], "region": resource["region"], "breaks": breaks, "facts": facts}


def _open_ports(groups) -> dict:
    """Security group -> sensitive ports it opens to the whole internet."""
    found = {}
    for g in groups:
        for p in g.get("IpPermissions") or []:
            if not any(r.get("CidrIp") == "0.0.0.0/0" for r in p.get("IpRanges") or []) and not any(r.get("CidrIpv6") == "::/0" for r in p.get("Ipv6Ranges") or []): continue
            low, high = (0, 65535) if p.get("IpProtocol") == "-1" else (p.get("FromPort", 0), p.get("ToPort", 65535))
            if p.get("IpProtocol") in ("tcp", "6", "-1"): found.setdefault(g["GroupId"], set()).update(port for port in SENSITIVE if low <= port <= high)
    return found


def _instances(read, region, now):
    rows = [i for r in read("ec2", region, "DescribeInstances", "Reservations") for i in r.get("Instances") or []]
    checks = {s["InstanceId"]: s for s in read("ec2", region, "DescribeInstanceStatus", "InstanceStatuses")}
    items, found = [], []
    for i in rows:
        if i["State"]["Name"] == "terminated": continue
        cluster = next((t["Key"].rsplit("/", 1)[1] for t in i.get("Tags") or [] if t["Key"].startswith("kubernetes.io/cluster/")), None)
        item = _resource("ec2", i["InstanceId"], region, _name(i, i["InstanceId"]), i["State"]["Name"], [g["GroupId"] for g in i.get("SecurityGroups") or []],
                         size=i.get("InstanceType"), zone=(i.get("Placement") or {}).get("AvailabilityZone"), public=bool(i.get("PublicIpAddress")), cluster=cluster, launched=_iso(i.get("LaunchTime")))
        items.append(item); check = checks.get(i["InstanceId"], {})
        failed = [what for what, key in (("system", "SystemStatus"), ("instance", "InstanceStatus")) if (check.get(key) or {}).get("Status") == "impaired"]
        if failed: found.append(_finding("machine_check_failed", "high", item, True, checks=", ".join(failed)))
        for e in check.get("Events") or []:
            if str(e.get("Description", "")).startswith(("[Completed]", "[Canceled]")): continue
            days = (e["NotBefore"] - now).total_seconds() / 86400 if e.get("NotBefore") else None
            found.append(_finding("machine_maintenance", "high" if days is not None and days <= 3 else "medium", item, event=e.get("Code"), **({"days": round(days, 1)} if days is not None else {})))
    return items, found


def _volumes(read, region, now):
    items = [_resource("volume", v["VolumeId"], region, _name(v, v["VolumeId"]), v["State"], [a["InstanceId"] for a in v.get("Attachments") or [] if a.get("InstanceId")], size_gb=v.get("Size"), encrypted=bool(v.get("Encrypted")),
                       created=_iso(v.get("CreateTime"))) for v in read("ec2", region, "DescribeVolumes", "Volumes")]
    return items, [_finding("volume_unused", "low", v, size_gb=v["facts"]["size_gb"]) for v in items if v["state"] == "available" and now - (_time(v["facts"]["created"]) or now) > timedelta(days=7)]


def _databases(read, region, now):
    items, found = [], []
    for d in read("rds", region, "DescribeDBInstances", "DBInstances"):
        item = _resource("rds", d["DBInstanceIdentifier"], region, d["DBInstanceIdentifier"], d.get("DBInstanceStatus", "unknown"), [g["VpcSecurityGroupId"] for g in d.get("VpcSecurityGroups") or []],
                         size=d.get("DBInstanceClass"), engine=f"{d.get('Engine')} {d.get('EngineVersion')}", public=bool(d.get("PubliclyAccessible")), backup_days=d.get("BackupRetentionPeriod"),
                         several_zones=bool(d.get("MultiAZ")), port=(d.get("Endpoint") or {}).get("Port"))
        items.append(item)
        if item["state"] in RDS_BROKEN: found.append(_finding("database_down", "high", item, True, state=item["state"]))
        if d.get("BackupRetentionPeriod") == 0 and not d.get("ReadReplicaSourceDBInstanceIdentifier"): found.append(_finding("database_no_backup", "medium", item))
        end = (d.get("CertificateDetails") or {}).get("ValidTill")
        if end and (end - now).days <= 30: found.append(_finding("database_certificate", "high" if (end - now).days <= 7 else "medium", item, days=(end - now).days))
    return items, found


def _load_balancers(read, region, now):
    items, found, names = [], [], {}
    for b in read("elbv2", region, "DescribeLoadBalancers", "LoadBalancers"):
        names[b["LoadBalancerArn"]] = b["LoadBalancerName"]
        items.append(_resource("load_balancer", b["LoadBalancerName"], region, b["LoadBalancerName"], (b.get("State") or {}).get("Code", "unknown"), b.get("SecurityGroups") or [], family=b.get("Type"), public=b.get("Scheme") == "internet-facing", host=b.get("DNSName")))
        if items[-1]["state"] == "failed": found.append(_finding("balancer_failed", "high", items[-1], True))
    for g in read("elbv2", region, "DescribeTargetGroups", "TargetGroups"):
        health = read("elbv2", region, "DescribeTargetHealth", TargetGroupArn=g["TargetGroupArn"]).get("TargetHealthDescriptions") or []
        states = [(h.get("TargetHealth") or {}).get("State") for h in health]
        bad, good = states.count("unhealthy"), states.count("healthy")
        balancers = [names[a] for a in g.get("LoadBalancerArns") or [] if a in names]
        item = _resource("target_group", g["TargetGroupName"], region, g["TargetGroupName"], "unhealthy" if bad and not good else "degraded" if bad else "healthy" if good else "empty",
                         [*balancers, *(h["Target"]["Id"] for h in health if str(h["Target"]["Id"]).startswith("i-"))], targets=len(states), healthy=good, unhealthy=bad)
        items.append(item)
        if not balancers: continue
        if bad and not good: found.append(_finding("targets_all_down", "high", item, True, unhealthy=bad))
        elif bad: found.append(_finding("targets_some_down", "medium", item, unhealthy=bad, targets=len(states)))
        elif not states: found.append(_finding("targets_none", "medium", item))
    return items, found


def _kubernetes(read, region, now):
    items, found = [], []
    for name in read("eks", region, "ListClusters", "clusters")[:20]:
        c = read("eks", region, "DescribeCluster", name=name)["cluster"]; network = c.get("resourcesVpcConfig") or {}
        everyone = bool(network.get("endpointPublicAccess")) and "0.0.0.0/0" in (network.get("publicAccessCidrs") or [])
        item = _resource("eks", name, region, name, c.get("status", "UNKNOWN").lower(), [], version=c.get("version"), public=everyone)
        items.append(item); issues = [i.get("code") for i in (c.get("health") or {}).get("issues") or []]
        if item["state"] == "failed" or issues: found.append(_finding("cluster_unhealthy", "high", item, True, reasons=", ".join(filter(None, issues)) or item["state"]))
        if everyone: found.append(_finding("cluster_public", "medium", item))
        end = END_OF_LIFE.get(c.get("version", ""))
        if end and (days := (datetime.fromisoformat(end).date() - now.date()).days) <= 60: found.append(_finding("cluster_version", "medium", item, version=c["version"], days=days))
        for group in read("eks", region, "ListNodegroups", "nodegroups", clusterName=name)[:30]:
            g = read("eks", region, "DescribeNodegroup", clusterName=name, nodegroupName=group)["nodegroup"]; size = g.get("scalingConfig") or {}
            node = _resource("node_group", f"{name}/{group}", region, group, g.get("status", "UNKNOWN").lower(), [name], desired=size.get("desiredSize"), most=size.get("maxSize"), version=g.get("version"))
            items.append(node); issues = [i.get("code") for i in (g.get("health") or {}).get("issues") or []]
            if issues or node["state"] in ("degraded", "create_failed"): found.append(_finding("nodes_unhealthy", "high", node, True, reasons=", ".join(filter(None, issues)) or node["state"]))
    return items, found


def _alarms(read, region, now):
    items = [_resource("alarm", a["AlarmName"], region, scrub_text(a["AlarmName"])[:200], a.get("StateValue", "").lower(), [str(d["Value"]).rsplit("/", 1)[-1] if d["Name"] == "LoadBalancer" else d["Value"] for d in a.get("Dimensions") or [] if d.get("Name") in ("InstanceId", "DBInstanceIdentifier", "ClusterName")],
                       metric=f"{a.get('Namespace')}/{a.get('MetricName')}" if a.get("MetricName") else None, since=_iso(a.get("StateUpdatedTimestamp"))) for a in read("cloudwatch", region, "DescribeAlarms", "MetricAlarms")]
    return items, [_finding("alarm_on", "high", a, True, metric=a["facts"]["metric"] or "", since=a["facts"]["since"]) for a in items if a["state"] == "alarm"]


def _certificates(read, region, now):
    items, found = [], []
    for c in read("acm", region, "ListCertificates", "CertificateSummaryList", Includes={"keyTypes": KEY_TYPES}):
        end = c.get("NotAfter")
        items.append(_resource("certificate", c["CertificateArn"].rsplit("/", 1)[1], region, c.get("DomainName", ""), str(c.get("Status", "")).lower(), [], ends=_iso(end), in_use=bool(c.get("InUse"))))
        # ACM renews its own certificates 60 days ahead, so one in use this close to the end is not being renewed.
        if end and c.get("InUse") and (days := (end - now).days) <= 30: found.append(_finding("certificate_ending", "high" if days <= 7 else "medium", items[-1], days <= 0, days=days))
    return items, found


def _changes(read, account, region, since, now):
    """Who changed what, from CloudTrail. Only names and times: the event body can hold passwords, so it is never looked at."""
    rows = []
    for e in read("cloudtrail", region, "LookupEvents", "Events", StartTime=since, EndTime=now, LookupAttributes=[{"AttributeKey": "ReadOnly", "AttributeValue": "false"}]):
        service = str(e.get("EventSource", "")).split(".")[0]
        if service not in CHANGE_SOURCES: continue
        names = [str(r["ResourceName"]).rsplit("/", 1)[-1] if str(r["ResourceName"]).startswith("arn:") else str(r["ResourceName"]) for r in e.get("Resources") or [] if r.get("ResourceName")]
        # The thing that was changed comes first: an instance or database says more than the network it sits in.
        names.sort(key=lambda n: (n.startswith(("subnet-", "vpc-", "sg-", "eni-", "ami-")), n))
        rows.append({"id": content_hash([account.id, region, e["EventId"]])[:32], "cluster_id": f"aws:{account.id}", "namespace": region, "workload": f"{service}/{scrub_text(names[0])[:200] if names else '-'}", "change": "aws",
                     "at": e["EventTime"], "by": scrub_text(str(e.get("Username") or ""))[:100] or None, "touched": [scrub_text(n)[:200] for n in names[:10]],
                     "details": [{"field": "event", "container": None, "before": None, "after": str(e.get("EventName", ""))[:100]}]})
    return rows


def _exposed(items, ports) -> list[dict]:
    """Machines and databases that the internet can reach on a port that should not be public."""
    found = []
    for r in items:
        if not r["facts"].get("public") or r["type"] not in ("ec2", "rds") or r["state"] == "stopped": continue
        open_here = {p for g in r["links"] for p in ports.get(g, ())}
        if r["type"] == "rds": open_here &= {r["facts"].get("port")}
        if open_here: found.append(_finding("open_to_internet", "high", r, ports=", ".join(f"{p} ({SENSITIVE[p]})" for p in sorted(open_here))))
    return found


READERS = {"instances": _instances, "volumes": _volumes, "databases": _databases, "load_balancers": _load_balancers, "kubernetes": _kubernetes, "alarms": _alarms, "certificates": _certificates}


TYPES = {"instances": {"ec2"}, "volumes": {"volume"}, "databases": {"rds"}, "load_balancers": {"load_balancer", "target_group"}, "kubernetes": {"eks", "node_group"}, "alarms": {"alarm"}, "certificates": {"certificate"}}


def _kept(before, coverage, now) -> tuple[list, list]:
    """What the last reading knew about the parts that did not answer this time. Silence is not good news, but after a day it is no news."""
    silent = {(region, kind) for key, code in coverage.items() if code != "available" for region, part in [key.split("/")] for kind in TYPES.get(part, ())}
    def old(rows):
        found = [{**r, "stale_since": r.get("stale_since") or before.get("read_at")} for r in rows if (r["region"], r["type"]) in silent]
        return [r for r in found if now - (_time(r["stale_since"]) or now - timedelta(days=9)) < timedelta(days=1)]
    return old(before.get("resources") or []), [f for f in old(before.get("findings") or []) if f["rule"] != "open_to_internet"]


def collect(reader, previous=None, now=None) -> tuple[dict, list[dict]]:
    """One reading of an account: (document, changes). Each part of each region may fail on its own."""
    now, account, coverage = now or datetime.now(timezone.utc), reader.account, {}
    items, found, changes = [], [], []
    before = previous or {}
    try: reader.open()
    except AwsError as error:
        coverage = {f"{region}/{part}": error.code for region in account.regions for part in PARTS}
        items, found = _kept(before, coverage, now)
        return {"cursors": {}, "truncated": False, "read_at": None, **before, "id": account.id, "account_id": account.account_id, "at": now.isoformat(), "error": error.code, "coverage": coverage,
                "resources": items, "findings": found, "calls": reader.calls}, []
    cursors = dict(before.get("cursors") or {})
    for region in account.regions:
        here = []
        for part, read in READERS.items():
            answer, coverage[f"{region}/{part}"] = _part(lambda: read(reader.read, region, now))
            if answer: here += answer[0]; found += answer[1]
        exposed, coverage[f"{region}/firewalls"] = _part(lambda: _exposed(here, _open_ports(reader.read("ec2", region, "DescribeSecurityGroups", "SecurityGroups"))))
        found += exposed or []
        # CloudTrail delivers up to a quarter of an hour late; events seen twice are stored once.
        since = max(_time(cursors.get(region)) or now - timedelta(hours=2), now - timedelta(hours=24)) - timedelta(minutes=20)
        rows, coverage[f"{region}/changes"] = _part(lambda: _changes(reader.read, account, region, since, now))
        if rows is not None: changes += rows; cursors[region] = now.isoformat()
        items += here
    old_items, old_found = _kept(before, coverage, now); items += old_items
    for f in found: f["id"] = content_hash([account.id, f["region"], f["rule"], f["type"], f["resource"], str(f["facts"].get("event", ""))])[:32]
    found += old_found
    found.sort(key=lambda f: ({"high": 0, "medium": 1, "low": 2}[f["level"]], f["name"], f["id"]))
    items.sort(key=lambda r: (r["type"], r["region"], r["name"]))
    return {"id": account.id, "account_id": account.account_id, "at": now.isoformat(), "read_at": now.isoformat(), "error": None, "coverage": coverage, "cursors": cursors, "calls": reader.calls,
            "resources": items[:MOST], "truncated": len(items) > MOST, "findings": found[:500]}, changes


def open_incidents(document, service, now) -> int:
    """What is broken now becomes an incident like any other. It closes by itself once a later reading no longer finds it."""
    count = 0
    for f in document["findings"]:
        if not f["breaks"]: continue
        name = f"{document['id']}:{f['resource']}"
        facts = ", ".join(f"{k}: {v}" for k, v in f["facts"].items() if v not in (None, ""))
        evidence = {"pod": {"metadata": {"name": name, "namespace": SOURCE}, "source": "aws"}, "events": [], "logs": {}, "logs_unavailable": [], "metrics": {"status": "unavailable", "reason": "aws"}, "gitops": [],
                    "owner": {"status": "unavailable", "reason": "aws", "gitops": []}, "alert": {"name": f["rule"], "severity": "critical", "summary": f"{f['type']} {f['name']} in {f['region']} ({facts})", "description": ""}}
        doc = new_incident(fingerprint=content_hash(workload_key(EXTERNAL, SOURCE, f["type"], name)), cluster_id=EXTERNAL, namespace=SOURCE, pod=name, workload=(f["type"], name), found=[EARLY], evidence=evidence,
                           at=now.isoformat(), severity="critical")
        doc["held_until"] = (now + max(HOLD, timedelta(seconds=3 * settings.aws_scan_seconds))).isoformat()  # one missed reading does not close it
        service.save(doc, "aws-watch"); count += 1
    return count


def scan(accounts, documents, telemetry, service=None, *, token_file="", now=None, reader_factory=Reader, incidents=True) -> dict:
    now, totals = now or datetime.now(timezone.utc), {"accounts": len(accounts), "resources": 0, "findings": 0, "changes": 0, "incidents": 0, "failed": []}
    for account in accounts:
        found, changes = collect(reader_factory(account, token_file), documents.get(KIND, account.id), now)
        documents.put(KIND, account.id, found)
        if changes: telemetry.add_changes(changes)
        if found["error"]: totals["failed"].append(account.id)
        totals["resources"] += len(found["resources"]); totals["findings"] += len(found["findings"]); totals["changes"] += len(changes)
        if service is not None and incidents: totals["incidents"] += open_incidents(found, service, now)
    return totals


def machines_of(row, documents) -> set[str]:
    """The EC2 instances under an incident: the node itself, or the nodes its pods run on."""
    from . import inventory, resources
    measured = documents.get(resources.KIND, row["cluster_id"])
    known = {n["name"]: n.get("instance") for n in (measured or {}).get("nodes", [])}
    if row["workload"]["kind"] == "Node": nodes = {row["workload"]["name"]}
    else:
        snapshot = documents.get(inventory.KIND, f"{row['cluster_id']}/{row['namespace']}") or {"workloads": []}
        nodes = {p.get("node") for w in snapshot["workloads"] if (w["kind"], w["name"]) == (row["workload"]["kind"], row["workload"]["name"]) for p in w.get("pods") or []}
    return {known[n] for n in nodes if known.get(n)}


def changes_under(row, documents, telemetry, since, until) -> list[dict]:
    """Changes made in AWS to the machines this incident runs on."""
    machines = machines_of(row, documents) if row["cluster_id"] != EXTERNAL else {row["workload"]["name"].split(":", 1)[-1]} if row["namespace"] == SOURCE else set()
    accounts = documents.list(KIND) if machines else []
    scope = {f"aws:{key}": {c.split("/")[0] for c in doc["coverage"]} for key, doc in accounts}
    return [c for c in telemetry.changes(scope, since=since, until=until, limit=500) if machines & {*c.get("touched", ()), c["workload"].split("/", 1)[1]}] if scope else []
