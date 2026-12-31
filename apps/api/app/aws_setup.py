"""What to paste where in AWS, so AIOps can sign in. Pure text: nothing here contacts AWS.

Every role takes two different documents. The trust policy says WHO may use the role and is asked for first ("Custom trust
policy"). The permissions policy says WHAT the role may do and is a policy of its own. Swapping them is the usual mistake: AWS then
reports a missing Principal and an unexpected Resource.
"""
from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import aws_watch
from .iac_bundle import MANAGED

NAMES = {"read": "aiops-reader", "deploy": "aiops-deployer"}
BOUNDARY = "aiops-boundary"
# What the Terraform page can design. Nothing outside this list can be created, whatever the plan says.
SERVICES = ("acm", "application-autoscaling", "autoscaling", "ec2", "ecr", "ecs", "eks", "elasticache", "elasticloadbalancing", "kms", "logs", "rds", "secretsmanager", "sqs", "wafv2")


class Setup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: Literal["read", "deploy"] = "read"
    method: Literal["access_key", "web_identity", "base_role"] = "access_key"
    account_id: str = Field(pattern=r"^\d{12}$")
    region: str = Field(default="ap-southeast-1", pattern=r"^[a-z]{2}(-[a-z]+)+-\d$")
    user: str = Field(default="aiops", pattern=r"^[A-Za-z0-9+=,.@_-]{1,64}$")
    external_id: str = Field(default="", pattern=r"^([A-Za-z0-9+=,.@:/_-]{8,128})?$")
    issuer: str = Field(default="", pattern=r"^([A-Za-z0-9.-]{3,200}(/[A-Za-z0-9._/-]{0,200})?)?$")
    namespace: str = Field(default="aiops", pattern=r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
    prefix: str = Field(default="tf", pattern=r"^[a-z][a-z0-9-]{0,14}[a-z0-9]$")  # names of everything the deploy role may create start with this
    base_role: str = Field(default="aiops-base", pattern=r"^[A-Za-z0-9+=,.@_-]{1,64}$")

    @model_validator(mode="after")
    def complete(self):
        if self.method == "web_identity" and not self.issuer: raise ValueError("issuer_required")
        if self.method == "web_identity" and self.purpose == "deploy": raise ValueError("deploy_needs_access_key_or_base_role")
        if self.prefix.startswith("aiops"): raise ValueError("prefix_reserved")
        return self


def partition(region): return "aws-cn" if region.startswith("cn-") else "aws-us-gov" if region.startswith("us-gov-") else "aws"


def role_arn(s: Setup) -> str: return f"arn:{partition(s.region)}:iam::{s.account_id}:role/{NAMES[s.purpose]}"


def trust(s: Setup) -> dict:
    """Who may use the role. Always names one identity, never the whole account."""
    root = f"arn:{partition(s.region)}:iam::{s.account_id}"
    if s.method == "web_identity":
        return {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Federated": f"{root}:oidc-provider/{s.issuer}"}, "Action": "sts:AssumeRoleWithWebIdentity",
                "Condition": {"StringEquals": {f"{s.issuer}:aud": "sts.amazonaws.com", f"{s.issuer}:sub": f"system:serviceaccount:{s.namespace}:aiops-reader"}}}]}
    who = f"{root}:user/{s.user}" if s.method == "access_key" else f"{root}:role/{s.base_role}"
    return {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"AWS": who}, "Action": "sts:AssumeRole",
            **({"Condition": {"StringEquals": {"sts:ExternalId": s.external_id}}} if s.external_id else {})}]}


def boundary(s: Setup) -> dict:
    """The most any role that Terraform creates can ever do: run the service, never change access."""
    runtime = ["autoscaling:Describe*", "autoscaling:UpdateAutoScalingGroup", "ec2:*", "ecr:*", "eks:*", "eks-auth:*", "elasticache:Connect", "elasticloadbalancing:*", "kms:Decrypt", "kms:GenerateDataKey", "logs:*",
               "s3:DeleteObject", "s3:GetObject", "s3:ListBucket", "s3:PutObject", "secretsmanager:GetSecretValue", "sqs:*", "ssm:UpdateInstanceInformation", "ssmmessages:*"]
    return {"Version": "2012-10-17", "Statement": [{"Sid": "RuntimeServicesOnly", "Effect": "Allow", "Action": runtime, "Resource": "*"},
            {"Sid": "NeverChangeAccess", "Effect": "Deny", "Action": ["iam:*", "organizations:*", "account:*"], "Resource": "*"}]}


def deploy_policy(s: Setup) -> dict:
    """Only the services the page can design, one region, and roles that carry the boundary and the agreed prefix."""
    part, roles = partition(s.region), f"arn:{partition(s.region)}:iam::{s.account_id}"
    own, limit = f"{roles}:role/{s.prefix}-*", {"iam:PermissionsBoundary": f"{roles}:policy/{BOUNDARY}"}
    managed = sorted({f"arn:{part}:iam::aws:policy/{name}" for names in MANAGED.values() for name in names})
    allow = lambda sid, action, resource, **condition: {"Sid": sid, "Effect": "Allow", "Action": action, "Resource": resource, **({"Condition": condition} if condition else {})}
    return {"Version": "2012-10-17", "Statement": [
        allow("ServicesOfTheDesigns", [f"{name}:*" for name in SERVICES], "*", StringEquals={"aws:RequestedRegion": s.region}),
        allow("OwnBuckets", "s3:*", [f"arn:{part}:s3:::{s.prefix}-*-data-*", f"arn:{part}:s3:::{s.prefix}-*-logs-*"]),
        allow("DnsRecords", ["route53:ChangeResourceRecordSets", "route53:Get*", "route53:List*"], "*"),
        allow("ReadConfiguration", ["iam:GetRole", "iam:GetRolePolicy", "iam:GetInstanceProfile", "iam:List*", "ssm:GetParameter"], "*"),
        allow("RolesOnlyInsideTheBoundary", ["iam:CreateRole", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:PutRolePermissionsBoundary"], own, StringEquals=limit),
        allow("AttachOnlyTheseAwsPolicies", ["iam:AttachRolePolicy", "iam:DetachRolePolicy"], own, StringEquals=limit, ArnEquals={"iam:PolicyARN": managed}),
        allow("ManageOwnRoles", ["iam:DeleteRole", "iam:TagRole", "iam:UntagRole", "iam:UpdateAssumeRolePolicy", "iam:CreateInstanceProfile", "iam:DeleteInstanceProfile", "iam:AddRoleToInstanceProfile",
                                 "iam:RemoveRoleFromInstanceProfile", "iam:TagInstanceProfile"], [own, f"{roles}:instance-profile/{s.prefix}-*"]),
        allow("HandOwnRolesToAwsServices", "iam:PassRole", own, StringLike={"iam:PassedToService": "*.amazonaws.com"}),
        allow("ServiceLinkedRoles", ["iam:CreateServiceLinkedRole", "iam:GetServiceLinkedRoleDeletionStatus"], f"{roles}:role/aws-service-role/*"),
        {"Sid": "NeverTouchAiops", "Effect": "Deny", "Action": "iam:*", "Resource": [f"{roles}:role/aiops-*", f"{roles}:user/*", f"{roles}:policy/*"]}]}


def assume_only(s: Setup) -> dict:
    """The access key, or the base role, may do exactly this and nothing else."""
    return {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "sts:AssumeRole", "Resource": role_arn(s)}]}


def _file(name, document): return f"cat > {name} <<'EOF'\n{json.dumps(document, indent=2)}\nEOF"


def commands(s: Setup) -> str:
    """The same steps for the AWS CLI or CloudShell. Values were checked against strict patterns, so none can end the quoting."""
    name, account, part = NAMES[s.purpose], s.account_id, partition(s.region)
    lines = ["set -eu", f'[ "$(aws sts get-caller-identity --query Account --output text)" = {account} ] || {{ echo "This is another AWS account"; exit 1; }}']
    if s.method == "access_key":
        lines += ["# 1. A user that may do nothing but use the role", f"aws iam get-user --user-name '{s.user}' >/dev/null 2>&1 || aws iam create-user --user-name '{s.user}'",
                  _file("aiops-assume.json", assume_only(s)), f"aws iam put-user-policy --user-name '{s.user}' --policy-name use-{name} --policy-document file://aiops-assume.json", "sleep 10  # a new user is visible to IAM after a few seconds"]
    if s.purpose == "deploy":
        lines += ["# The upper limit for every role that Terraform creates", _file("aiops-boundary.json", boundary(s)), f"aws iam create-policy --policy-name {BOUNDARY} --policy-document file://aiops-boundary.json"]
    lines += ["# 2. The role: the trust policy says who may use it", _file("aiops-trust.json", trust(s)), f"aws iam create-role --role-name {name} --max-session-duration 3600 --assume-role-policy-document file://aiops-trust.json",
              "# 3. The permissions policy says what the role may do", _file("aiops-permissions.json", permissions(s)),
              f"aws iam create-policy --policy-name {name} --policy-document file://aiops-permissions.json", f"aws iam attach-role-policy --role-name {name} --policy-arn arn:{part}:iam::{account}:policy/{name}"]
    if s.method == "access_key": lines += ["# 4. The key to enter in AIOps. AWS shows the secret once.", f"aws iam create-access-key --user-name '{s.user}' --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text"]
    return "\n".join(lines) + "\n"


def permissions(s: Setup) -> dict: return aws_watch.policy() if s.purpose == "read" else deploy_policy(s)


def guide(s: Setup) -> dict:
    return {"role_name": NAMES[s.purpose], "role_arn": role_arn(s), "user": s.user if s.method == "access_key" else None, "trust": trust(s), "permissions": permissions(s),
            "assume": assume_only(s) if s.method != "web_identity" else None, "boundary": boundary(s) if s.purpose == "deploy" else None, "boundary_arn": f"arn:{partition(s.region)}:iam::{s.account_id}:policy/{BOUNDARY}" if s.purpose == "deploy" else None, "commands": commands(s)}


def looks_like(document) -> str:
    """'trust', 'permissions' or 'unknown', to tell someone which of the two they are holding."""
    try: statements = document["Statement"] if isinstance(document["Statement"], list) else [document["Statement"]]
    except (KeyError, TypeError): return "unknown"
    if any("Principal" in x for x in statements) and all(re.fullmatch(r"sts:(AssumeRole\w*|TagSession|SetSourceIdentity)", a) for x in statements for a in ([x["Action"]] if isinstance(x.get("Action"), str) else x.get("Action", [""]))): return "trust"
    return "permissions" if all("Resource" in x or "NotResource" in x for x in statements) else "unknown"
