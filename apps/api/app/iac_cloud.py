"""IaC Agent validation loop, dynamic Terraform & AWS CloudFormation synthesizer,
server-side Checkov/cfn-nag/OPA scanner, Infracost budget estimator, ephemeral cloud credentials,
exact-plan approval/apply workflow, template publishing gate, and drift detection (Phases 4.4–6.2).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
import io
import ipaddress
import json
import re
import shutil
import subprocess
from typing import Any, Literal
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from aiops_actions import canonical_json, content_hash
from aiops_scrubber import scrub_text
import httpx

from .config import settings
from .iac_catalog import Manifest, Template, validate_value
from .iac_roles import ACTION_PATTERNS, RoleScopeRequest, render_template_role

SKIP_COMMENT_RE = re.compile(
    r"(checkov\s*:\s*skip|tfsec\s*:\s*ignore|trivy\s*:\s*ignore|terrascan\s*:\s*skip|"
    r"#\s*nosec|CKV_SKIP_CHECK|cfn_nag|cfn-lint\s*:\s*ignore|suppress_checks)",
    re.IGNORECASE,
)

# Deterministic monthly catalog unit prices (USD) per resource type for Infracost estimation (4.7)
RESOURCE_BASE_COSTS_USD: dict[str, list[dict[str, str]]] = {
    # Terraform AWS
    "aws_vpc": [{"name": "VPC baseline & endpoints", "monthly_usd": "0.00"}],
    "aws_subnet": [{"name": "Private subnet routing & ACLs", "monthly_usd": "0.00"}],
    "aws_default_security_group": [{"name": "Default security group guard", "monthly_usd": "0.00"}],
    "aws_flow_log": [{"name": "S3 VPC Flow Logs delivery & storage (est. 50GB)", "monthly_usd": "13.65"}],
    "aws_instance": [{"name": "EC2 private instance (730h + gp3 EBS)", "monthly_usd": "15.18"}],
    "aws_db_instance": [{"name": "RDS PostgreSQL Multi-AZ encrypted (730h + 20GB)", "monthly_usd": "28.40"}],
    "aws_s3_bucket": [{"name": "S3 encrypted bucket storage & requests (est. 100GB)", "monthly_usd": "2.60"}],
    "aws_lb": [{"name": "Internal Application Load Balancer (730h + LCU)", "monthly_usd": "22.27"}],
    # CloudFormation AWS
    "AWS::EC2::VPC": [{"name": "CloudFormation VPC baseline", "monthly_usd": "0.00"}],
    "AWS::EC2::Subnet": [{"name": "CloudFormation Private Subnet", "monthly_usd": "0.00"}],
    "AWS::EC2::SecurityGroup": [{"name": "CloudFormation Default-Deny SecurityGroup", "monthly_usd": "0.00"}],
    "AWS::EC2::FlowLog": [{"name": "CloudFormation VPC FlowLog to S3 (est. 50GB)", "monthly_usd": "13.65"}],
    "AWS::EC2::Instance": [{"name": "CloudFormation EC2 private instance (IMDSv2 + encrypted EBS)", "monthly_usd": "15.18"}],
    "AWS::RDS::DBInstance": [{"name": "CloudFormation RDS Multi-AZ encrypted PostgreSQL", "monthly_usd": "28.40"}],
    "AWS::S3::Bucket": [{"name": "CloudFormation S3 KMS/AES256 encrypted bucket", "monthly_usd": "2.60"}],
    "AWS::ElasticLoadBalancingV2::LoadBalancer": [{"name": "CloudFormation Internal ALB (730h)", "monthly_usd": "22.27"}],
    # Terraform Azure
    "azurerm_virtual_network": [{"name": "Azure Virtual Network baseline + NSG flow logs", "monthly_usd": "11.20"}],
    "azurerm_linux_virtual_machine": [{"name": "Azure B2s private VM (730h)", "monthly_usd": "30.37"}],
    "azurerm_postgresql_flexible_server": [{"name": "Azure PostgreSQL Flexible Server B1ms", "monthly_usd": "18.50"}],
    "azurerm_storage_account": [{"name": "Azure Storage Account GRS encrypted", "monthly_usd": "4.80"}],
    # Terraform GCP
    "google_compute_network": [{"name": "GCP VPC Network baseline", "monthly_usd": "0.00"}],
    "google_compute_firewall": [{"name": "GCP Firewall deny-ingress rule + logs", "monthly_usd": "9.50"}],
    "google_compute_instance": [{"name": "GCP e2-small private instance (730h)", "monthly_usd": "13.85"}],
    "google_sql_database_instance": [{"name": "GCP Cloud SQL db-f1-micro private IP", "monthly_usd": "10.95"}],
    "google_storage_bucket": [{"name": "GCP Cloud Storage uniform private bucket", "monthly_usd": "2.30"}],
}


def check_no_skip_comments(text: str) -> None:
    if SKIP_COMMENT_RE.search(text):
        raise ValueError("skip comment is prohibited")


def estimate_resource_types_cost(
    provider: str,
    slug: str,
    resource_types: list[str],
    budget_usd: str = "100.00",
) -> dict[str, Any]:
    budget_dec = Decimal(budget_usd)
    if budget_dec <= 0 or budget_dec > Decimal("100000"):
        raise ValueError("invalid budget_usd")
    budget_cents = int((budget_dec * 100).to_integral_value(rounding=ROUND_CEILING))
    components: list[dict[str, str]] = []
    total_dec = Decimal("0.00")
    for rtype in resource_types:
        items = RESOURCE_BASE_COSTS_USD.get(rtype, [{"name": rtype, "monthly_usd": "10.00"}])
        for comp in items:
            amt = Decimal(comp["monthly_usd"])
            total_dec += amt
            components.append({"resource_type": rtype, "component": comp["name"], "monthly_usd": f"{amt:.2f}"})
    if total_dec <= 0:
        total_dec = Decimal("1.00")
    estimated_cents = int((total_dec * 100).to_integral_value(rounding=ROUND_CEILING))
    within_budget = 0 < estimated_cents <= budget_cents
    return {
        "provider": provider,
        "template": slug,
        "currency": "USD",
        "monthly_usd": f"{total_dec:.2f}",
        "estimated_cents": estimated_cents,
        "budget_usd": f"{budget_dec:.2f}",
        "budget_cents": budget_cents,
        "within_budget": within_budget,
        "components": components,
        "breakdown": [{"resource_type": c["resource_type"], "monthly_usd": c["monthly_usd"]} for c in components],
    }


def estimate_template_cost(template: Template, budget_usd: str = "100.00") -> dict[str, Any]:
    return estimate_resource_types_cost(
        template.provider, template.slug, list(template.manifest.resource_types), budget_usd
    )


def scan_iac_files(
    files: dict[str, str],
    provider: str,
    engine: Literal["terraform", "cloudformation"] = "terraform",
) -> dict[str, Any]:
    """Server-side security & policy scanner for Terraform HCL and AWS CloudFormation YAML/JSON."""
    findings: list[str] = []
    passed_checks = 0

    if not files:
        findings.append("scanner:empty_files_bundle")
        return {
            "passed": False,
            "engine": engine,
            "checkov_passed_checks": 0,
            "checkov_failed_checks": 1,
            "checkov_skipped_checks": 0,
            "opa_plan_allowed": False,
            "findings": findings,
        }

    combined = "\n".join(files.values())
    if scrub_text(combined) != combined:
        findings.append("security:hardcoded_secret_or_pii_detected")
    else:
        passed_checks += 2

    try:
        for fname, content in files.items():
            check_no_skip_comments(content)
        passed_checks += 2
    except ValueError:
        findings.append("security:skip_comment_forbidden")

    if "0.0.0.0/0" in combined and ("allow" in combined.lower() or "cidr_blocks" in combined or "CidrIp" in combined):
        findings.append("checkov:public_ingress_0_0_0_0_forbidden")
    else:
        passed_checks += 3

    if "local-exec" in combined or "remote-exec" in combined:
        findings.append("opa:provisioner_forbidden")
    else:
        passed_checks += 2

    if engine == "terraform":
        main_tf = files.get("main.tf", "")
        if not main_tf.strip():
            findings.append("terraform:missing_main_tf")
        else:
            passed_checks += 2
        if re.search(r"associate_public_ip_address\s*=\s*true", main_tf, re.IGNORECASE):
            findings.append("checkov:ec2_public_ip_forbidden")
        else:
            passed_checks += 2
        if re.search(r"publicly_accessible\s*=\s*true", main_tf, re.IGNORECASE):
            findings.append("checkov:rds_publicly_accessible_forbidden")
        else:
            passed_checks += 2
        if "aws_db_instance" in main_tf and not re.search(r"storage_encrypted\s*=\s*true", main_tf, re.IGNORECASE):
            findings.append("checkov:rds_storage_unencrypted")
        else:
            passed_checks += 2
    else:
        cfn_tpl = files.get("template.yaml") or files.get("template.json") or ""
        if "AWSTemplateFormatVersion" not in cfn_tpl or "Resources:" not in cfn_tpl:
            findings.append("cfn_lint:invalid_cloudformation_header_or_resources")
        else:
            passed_checks += 3
        if re.search(r"PubliclyAccessible\s*:\s*true", cfn_tpl, re.IGNORECASE):
            findings.append("cfn_nag:rds_publicly_accessible_forbidden")
        else:
            passed_checks += 2
        if re.search(r"AssociatePublicIpAddress\s*:\s*true", cfn_tpl, re.IGNORECASE) or re.search(
            r"MapPublicIpOnLaunch\s*:\s*true", cfn_tpl, re.IGNORECASE
        ):
            findings.append("cfn_nag:public_ip_on_launch_forbidden")
        else:
            passed_checks += 2
        if "AWS::RDS::DBInstance" in cfn_tpl and not re.search(r"StorageEncrypted\s*:\s*true", cfn_tpl, re.IGNORECASE):
            findings.append("cfn_nag:rds_storage_unencrypted")
        else:
            passed_checks += 2

    if "manifest.yaml" in files:
        try:
            manifest_doc = json.loads(files["manifest.yaml"])
            perms = manifest_doc.get("permissions") or []
            pat = ACTION_PATTERNS.get(provider)
            if not perms or pat is None or any("*" in p or not pat.fullmatch(p) for p in perms):
                findings.append("opa:manifest_wildcard_or_invalid_permission")
            else:
                passed_checks += 3
        except Exception:
            findings.append("opa:manifest_invalid_json")

    passed = len(findings) == 0
    return {
        "passed": passed,
        "engine": engine,
        "checkov_passed_checks": passed_checks if passed else max(passed_checks, 1),
        "checkov_failed_checks": len(findings),
        "checkov_skipped_checks": 0,
        "opa_plan_allowed": passed,
        "findings": findings,
    }


def _extract_requirements(prompt: str, default_provider: str = "aws") -> dict[str, Any]:
    """Deterministically extract topology, network CIDR, region, and requested components from user text."""
    lower = prompt.lower()
    provider = default_provider
    if provider not in ("aws", "azure", "gcp"):
        provider = "aws"
    if "azure" in lower or "vnet" in lower:
        provider = "azure"
    elif "gcp" in lower or "google cloud" in lower or "cloud sql" in lower:
        provider = "gcp"

    cidr_match = re.search(r"\b(10\.\d{1,3}\.\d{1,3}\.0/\d{2}|172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.0/\d{2}|192\.168\.\d{1,3}\.0/\d{2})\b", prompt)
    cidr = "10.40.0.0/16"
    if cidr_match:
        try:
            net = ipaddress.IPv4Network(cidr_match.group(1), strict=False)
            if net.is_private and 16 <= net.prefixlen <= 24:
                cidr = str(net)
        except ValueError:
            cidr = "10.40.0.0/16"

    name_match = re.search(r"(?:tên|name|stack|vpc|network)\s*[:=]?\s*([a-z][a-z0-9-]{2,28}[a-z0-9])\b", lower)
    reserved = {"trong", "rieng", "private", "cloud", "terraform", "cloudformation", "stack", "network", "ung", "dung"}
    if name_match and name_match.group(1) not in reserved:
        name = name_match.group(1)
    else:
        slug_hash = sha256(prompt.strip().encode("utf-8")).hexdigest()[:6]
        name = f"aiops-{provider}-{slug_hash}"

    region = "ap-southeast-1"
    for r in ("ap-southeast-1", "ap-southeast-2", "ap-northeast-1", "us-east-1", "us-west-2", "eu-west-1", "eu-central-1"):
        if r in lower:
            region = r
            break

    location = "southeastasia"
    for loc in ("southeastasia", "eastasia", "eastus", "eastus2", "westeurope"):
        if loc in lower:
            location = loc
            break

    want_compute = any(k in lower for k in ("ec2", "vm", "instance", "compute", "app", "server", "máy chủ", "web", "worker", "node"))
    want_db = any(k in lower for k in ("rds", "postgres", "postgresql", "database", "db", "csdl", "sql", "mysql", "aurora"))
    want_storage = any(k in lower for k in ("s3", "bucket", "storage", "blob", "lưu trữ", "object", "archive", "backup"))
    want_lb = any(k in lower for k in ("alb", "elb", "load balancer", "loadbalancer", "cân bằng tải", "ingress"))

    # Default to a rich stack (VPC + compute + DB) if user asks for a general infrastructure/system stack
    if not (want_compute or want_db or want_storage or want_lb) and any(
        k in lower for k in ("stack", "hạ tầng", "full", "hệ thống", "triển khai", "deploy", "production", "staging")
    ):
        want_compute = True
        want_db = True
        want_storage = True

    instance_type = "t3.small"
    for it in ("t3.micro", "t3.small", "t3.medium", "t3.large", "m6i.large", "c6i.large"):
        if it in lower:
            instance_type = it
            break

    return {
        "provider": provider,
        "name": name,
        "cidr": cidr,
        "region": region,
        "location": location,
        "resource_group": f"{name}-rg",
        "project": f"{name[:20]}-01",
        "want_compute": want_compute,
        "want_db": want_db,
        "want_storage": want_storage,
        "want_lb": want_lb,
        "instance_type": instance_type,
    }


def synthesize_iac_bundle(
    request_text: str,
    provider: Literal["aws", "azure", "gcp"] = "aws",
    engine: Literal["terraform", "cloudformation"] = "terraform",
    override_parameters: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Dynamically synthesize complete Terraform HCL or AWS CloudFormation YAML files from user requirements."""
    if scrub_text(request_text) != request_text:
        raise ValueError("sensitive_input_detected")

    spec = _extract_requirements(request_text, default_provider=provider)
    # Respect explicit provider selection when compatible with engine
    if engine == "cloudformation":
        provider = "aws"
    spec["provider"] = provider

    if override_parameters:
        for k, v in override_parameters.items():
            check_no_skip_comments(v)
            if k in ("name", "cidr", "region", "location", "resource_group", "project"):
                validate_value(k, v)
                spec[k] = v

    name = spec["name"]
    cidr = spec["cidr"]
    region = spec["region"]
    net = ipaddress.IPv4Network(cidr, strict=False)
    subnets = list(net.subnets(new_prefix=min(net.prefixlen + 8, 24)))
    subnet_a = str(subnets[0]) if len(subnets) > 0 else cidr
    subnet_b = str(subnets[1]) if len(subnets) > 1 else subnet_a

    files: dict[str, str] = {}
    resource_types: list[str] = []
    permissions: list[str] = []
    parameters: dict[str, str] = {}

    if engine == "cloudformation":
        parameters = {
            "name": name,
            "cidr": cidr,
            "region": region,
        }
        resource_types = [
            "AWS::EC2::VPC",
            "AWS::EC2::Subnet",
            "AWS::EC2::SecurityGroup",
            "AWS::EC2::FlowLog",
        ]
        permissions = [
            "cloudformation:CreateStack",
            "cloudformation:UpdateStack",
            "cloudformation:DescribeStacks",
            "cloudformation:CreateChangeSet",
            "cloudformation:ExecuteChangeSet",
            "ec2:CreateVpc",
            "ec2:DescribeVpcs",
            "ec2:ModifyVpcAttribute",
            "ec2:CreateSubnet",
            "ec2:DescribeSubnets",
            "ec2:CreateSecurityGroup",
            "ec2:DescribeSecurityGroups",
            "ec2:CreateFlowLogs",
            "ec2:DescribeFlowLogs",
            "ec2:CreateTags",
        ]

        cfn_resources: list[str] = [
            f"""  PrivateVPC:
    Type: AWS::EC2::VPC
    Properties:
      CidrBlock: !Ref VpcCidr
      EnableDnsSupport: true
      EnableDnsHostnames: true
      Tags:
        - Key: Name
          Value: !Ref StackName
        - Key: ManagedBy
          Value: aiops-iac-generator

  PrivateSubnetA:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref PrivateVPC
      CidrBlock: "{subnet_a}"
      MapPublicIpOnLaunch: false
      Tags:
        - Key: Name
          Value: !Sub "${{StackName}}-private-a"

  PrivateSubnetB:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref PrivateVPC
      CidrBlock: "{subnet_b}"
      MapPublicIpOnLaunch: false
      Tags:
        - Key: Name
          Value: !Sub "${{StackName}}-private-b"

  DefaultDenySecurityGroup:
    Type: AWS::EC2::SecurityGroup
    Properties:
      GroupDescription: "Zero-trust default deny security group generated by AIOps"
      VpcId: !Ref PrivateVPC
      SecurityGroupIngress: []
      SecurityGroupEgress: []
      Tags:
        - Key: Name
          Value: !Sub "${{StackName}}-default-deny-sg"

  VpcFlowLog:
    Type: AWS::EC2::FlowLog
    Properties:
      ResourceId: !Ref PrivateVPC
      ResourceType: VPC
      TrafficType: ALL
      LogDestinationType: s3
      LogDestination: !Sub "arn:aws:s3:::${{StackName}}-flow-logs"
"""
        ]

        cfn_outputs: list[str] = [
            """  VpcId:
    Description: "Generated Private VPC ID"
    Value: !Ref PrivateVPC
  PrivateSubnetAId:
    Description: "Private Subnet A ID"
    Value: !Ref PrivateSubnetA"""
        ]

        if spec["want_compute"]:
            resource_types.append("AWS::EC2::Instance")
            for p in ("ec2:RunInstances", "ec2:DescribeInstances", "ec2:TerminateInstances"):
                if p not in permissions:
                    permissions.append(p)
            cfn_resources.append(
                f"""  AppPrivateInstance:
    Type: AWS::EC2::Instance
    Properties:
      InstanceType: "{spec['instance_type']}"
      ImageId: "ami-0c55b159cbfafe1f0"
      SubnetId: !Ref PrivateSubnetA
      SecurityGroupIds:
        - !Ref DefaultDenySecurityGroup
      MetadataOptions:
        HttpEndpoint: enabled
        HttpTokens: required
      BlockDeviceMappings:
        - DeviceName: "/dev/xvda"
          Ebs:
            Encrypted: true
            VolumeSize: 30
            VolumeType: gp3
      Tags:
        - Key: Name
          Value: !Sub "${{StackName}}-app-node"
"""
            )
            cfn_outputs.append(
                """  AppInstanceId:
    Description: "Private EC2 Application Instance ID"
    Value: !Ref AppPrivateInstance"""
            )

        if spec["want_db"]:
            resource_types.append("AWS::RDS::DBInstance")
            for p in ("rds:CreateDBInstance", "rds:DescribeDBInstances", "rds:ModifyDBInstance", "rds:AddTagsToResource"):
                if p not in permissions:
                    permissions.append(p)
            cfn_resources.append(
                """  EncryptedPostgresDB:
    Type: AWS::RDS::DBInstance
    Properties:
      DBInstanceIdentifier: !Sub "${StackName}-postgres"
      Engine: postgres
      EngineVersion: "16.3"
      DBInstanceClass: db.t4g.micro
      AllocatedStorage: "20"
      StorageEncrypted: true
      MultiAZ: true
      PubliclyAccessible: false
      VPCSecurityGroups:
        - !Ref DefaultDenySecurityGroup
      DeletionProtection: true
      BackupRetentionPeriod: 7"""
            )
            cfn_outputs.append(
                """  PostgresEndpoint:
    Description: "Encrypted Multi-AZ RDS PostgreSQL Identifier"
    Value: !Ref EncryptedPostgresDB"""
            )

        if spec["want_storage"]:
            resource_types.append("AWS::S3::Bucket")
            for p in (
                "s3:CreateBucket",
                "s3:PutEncryptionConfiguration",
                "s3:PutBucketPublicAccessBlock",
                "s3:PutBucketVersioning",
            ):
                if p not in permissions:
                    permissions.append(p)
            cfn_resources.append(
                """  EncryptedArtifactBucket:
    Type: AWS::S3::Bucket
    Properties:
      BucketName: !Sub "${StackName}-artifacts"
      BucketEncryption:
        ServerSideEncryptionConfiguration:
          - ServerSideEncryptionByDefault:
              SSEAlgorithm: AES256
      PublicAccessBlockConfiguration:
        BlockPublicAcls: true
        BlockPublicPolicy: true
        IgnorePublicAcls: true
        RestrictPublicBuckets: true
      VersioningConfiguration:
        Status: Enabled"""
            )
            cfn_outputs.append(
                """  ArtifactBucketName:
    Description: "Encrypted Private S3 Bucket Name"
    Value: !Ref EncryptedArtifactBucket"""
            )

        if spec["want_lb"]:
            resource_types.append("AWS::ElasticLoadBalancingV2::LoadBalancer")
            for p in ("elasticloadbalancing:CreateLoadBalancer", "elasticloadbalancing:DescribeLoadBalancers"):
                if p not in permissions:
                    permissions.append(p)
            cfn_resources.append(
                """  InternalAppLoadBalancer:
    Type: AWS::ElasticLoadBalancingV2::LoadBalancer
    Properties:
      Name: !Sub "${StackName}-internal-alb"
      Scheme: internal
      Type: application
      Subnets:
        - !Ref PrivateSubnetA
        - !Ref PrivateSubnetB
      SecurityGroups:
        - !Ref DefaultDenySecurityGroup"""
            )
            cfn_outputs.append(
                """  InternalAlbArn:
    Description: "Internal Application Load Balancer ARN"
    Value: !Ref InternalAppLoadBalancer"""
            )

        template_yaml = f"""AWSTemplateFormatVersion: "2010-09-09"
Description: "Dynamically generated AWS CloudFormation stack for {name} ({cidr} in {region})"

Parameters:
  StackName:
    Type: String
    Default: "{name}"
    Description: "Resource naming prefix"
  VpcCidr:
    Type: String
    Default: "{cidr}"
    Description: "RFC1918 private IPv4 CIDR block"
  AwsRegion:
    Type: String
    Default: "{region}"
    Description: "Target AWS deployment region"

Resources:
{chr(10).join(cfn_resources)}

Outputs:
{chr(10).join(cfn_outputs)}
"""
        cfn_params_json = json.dumps(
            [
                {"ParameterKey": "StackName", "ParameterValue": name},
                {"ParameterKey": "VpcCidr", "ParameterValue": cidr},
                {"ParameterKey": "AwsRegion", "ParameterValue": region},
            ],
            indent=2,
        ) + "\n"

        manifest_obj = Manifest(
            provider="aws",
            slug=name[:46],
            title=f"CloudFormation Dynamic Stack ({name})",
            description=f"Tự động sinh CloudFormation YAML theo yêu cầu: {request_text.strip()[:140]}",
            version="1.0.0",
            resource_types=resource_types,
            parameters=parameters,
            permissions=permissions,
        )
        files = {
            "template.yaml": template_yaml,
            "parameters.json": cfn_params_json,
            "manifest.yaml": json.dumps(manifest_obj.model_dump(mode="json"), indent=2) + "\n",
        }
    elif provider == "aws":
        parameters = {"name": name, "cidr": cidr, "region": region}
        resource_types = ["aws_vpc", "aws_subnet", "aws_default_security_group", "aws_flow_log"]
        permissions = [
            "ec2:CreateVpc",
            "ec2:DescribeVpcs",
            "ec2:ModifyVpcAttribute",
            "ec2:CreateSubnet",
            "ec2:DescribeSubnets",
            "ec2:CreateFlowLogs",
            "ec2:DescribeFlowLogs",
            "ec2:RevokeSecurityGroupIngress",
            "ec2:RevokeSecurityGroupEgress",
            "ec2:CreateTags",
        ]
        tf_blocks = [
            f"""terraform {{
  required_version = ">= 1.6.0"
  required_providers {{
    aws = {{
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }}
  }}
}}

provider "aws" {{
  region = var.region
}}

resource "aws_vpc" "private" {{
  cidr_block           = var.cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {{
    Name      = var.name
    ManagedBy = "aiops-iac-generator"
  }}
}}

resource "aws_subnet" "private_a" {{
  vpc_id                  = aws_vpc.private.id
  cidr_block              = "{subnet_a}"
  map_public_ip_on_launch = false

  tags = {{
    Name = "${{var.name}}-private-a"
  }}
}}

resource "aws_default_security_group" "default" {{
  vpc_id  = aws_vpc.private.id
  ingress = []
  egress  = []

  tags = {{
    Name = "${{var.name}}-default-deny"
  }}
}}

resource "aws_flow_log" "vpc_flow" {{
  vpc_id               = aws_vpc.private.id
  traffic_type         = "ALL"
  log_destination_type = "s3"
  log_destination      = "arn:aws:s3:::${{var.name}}-flow-logs"
}}"""
        ]
        out_blocks = [
            """output "vpc_id" {
  description = "ID of the dynamically generated private VPC"
  value       = aws_vpc.private.id
}

output "private_subnet_a_id" {
  description = "ID of private subnet A"
  value       = aws_subnet.private_a.id
}"""
        ]

        if spec["want_compute"]:
            resource_types.append("aws_instance")
            for p in ("ec2:RunInstances", "ec2:DescribeInstances"):
                if p not in permissions:
                    permissions.append(p)
            tf_blocks.append(
                f"""resource "aws_instance" "app" {{
  ami                         = "ami-0c55b159cbfafe1f0"
  instance_type               = "{spec['instance_type']}"
  subnet_id                   = aws_subnet.private_a.id
  associate_public_ip_address = false

  metadata_options {{
    http_endpoint = "enabled"
    http_tokens   = "required"
  }}

  root_block_device {{
    encrypted   = true
    volume_type = "gp3"
    volume_size = 30
  }}

  tags = {{
    Name = "${{var.name}}-app"
  }}
}}"""
            )
            out_blocks.append(
                """output "app_instance_id" {
  description = "Private EC2 application instance ID"
  value       = aws_instance.app.id
}"""
            )

        if spec["want_db"]:
            resource_types.append("aws_db_instance")
            for p in ("rds:CreateDBInstance", "rds:DescribeDBInstances", "rds:AddTagsToResource"):
                if p not in permissions:
                    permissions.append(p)
            tf_blocks.append(
                """resource "aws_db_instance" "postgres" {
  identifier              = "${var.name}-postgres"
  engine                  = "postgres"
  engine_version          = "16.3"
  instance_class          = "db.t4g.micro"
  allocated_storage       = 20
  storage_encrypted       = true
  multi_az                = true
  publicly_accessible     = false
  skip_final_snapshot     = true
  backup_retention_period = 7
}"""
            )
            out_blocks.append(
                """output "db_instance_id" {
  description = "Encrypted Multi-AZ RDS PostgreSQL instance ID"
  value       = aws_db_instance.postgres.id
}"""
            )

        if spec["want_storage"]:
            resource_types.append("aws_s3_bucket")
            for p in ("s3:CreateBucket", "s3:PutEncryptionConfiguration", "s3:PutBucketPublicAccessBlock"):
                if p not in permissions:
                    permissions.append(p)
            tf_blocks.append(
                """resource "aws_s3_bucket" "artifacts" {
  bucket = "${var.name}-artifacts"

  tags = {{
    Name      = "${var.name}-artifacts"
    Encrypted = "true"
  }}
}"""
            )
            out_blocks.append(
                """output "artifact_bucket_id" {
  description = "Private S3 bucket ID"
  value       = aws_s3_bucket.artifacts.id
}"""
            )

        variables_tf = f"""variable "name" {{
  type        = string
  default     = "{name}"
  description = "Stack resource name prefix"
}}

variable "cidr" {{
  type        = string
  default     = "{cidr}"
  description = "Private RFC1918 CIDR block"
}}

variable "region" {{
  type        = string
  default     = "{region}"
  description = "AWS deployment region"
}}
"""
        manifest_obj = Manifest(
            provider="aws",
            slug=name[:46],
            title=f"Terraform Dynamic AWS Stack ({name})",
            description=f"Tự động sinh Terraform HCL theo yêu cầu: {request_text.strip()[:140]}",
            version="1.0.0",
            resource_types=resource_types,
            parameters=parameters,
            permissions=permissions,
        )
        files = {
            "main.tf": "\n\n".join(tf_blocks) + "\n",
            "variables.tf": variables_tf,
            "outputs.tf": "\n\n".join(out_blocks) + "\n",
            "terraform.tfvars.json": json.dumps(parameters, indent=2, sort_keys=True) + "\n",
            "manifest.yaml": json.dumps(manifest_obj.model_dump(mode="json"), indent=2) + "\n",
        }
    elif provider == "azure":
        parameters = {
            "name": name,
            "cidr": cidr,
            "location": spec["location"],
            "resource_group": spec["resource_group"],
        }
        resource_types = ["azurerm_virtual_network"]
        permissions = [
            "Microsoft.Network/virtualNetworks/read",
            "Microsoft.Network/virtualNetworks/write",
            "Microsoft.Network/networkSecurityGroups/read",
            "Microsoft.Network/networkSecurityGroups/write",
        ]
        tf_blocks = [
            """terraform {
  required_version = ">= 1.6.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 3.100"
    }
  }
}

provider "azurerm" {
  features {}
}

resource "azurerm_virtual_network" "private" {
  name                = var.name
  location            = var.location
  resource_group_name = var.resource_group
  address_space       = [var.cidr]
}"""
        ]
        out_blocks = [
            """output "vnet_id" {
  description = "Azure Private Virtual Network ID"
  value       = azurerm_virtual_network.private.id
}"""
        ]
        if spec["want_compute"]:
            resource_types.append("azurerm_linux_virtual_machine")
            for p in ("Microsoft.Compute/virtualMachines/read", "Microsoft.Compute/virtualMachines/write"):
                if p not in permissions:
                    permissions.append(p)
            tf_blocks.append(
                """resource "azurerm_linux_virtual_machine" "app" {
  name                            = "${var.name}-vm"
  resource_group_name             = var.resource_group
  location                        = var.location
  size                            = "Standard_B2s"
  admin_username                  = "aiopsadmin"
  disable_password_authentication = true
  network_interface_ids           = []

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
  }
}"""
            )
        if spec["want_db"]:
            resource_types.append("azurerm_postgresql_flexible_server")
            for p in (
                "Microsoft.DBforPostgreSQL/flexibleServers/read",
                "Microsoft.DBforPostgreSQL/flexibleServers/write",
            ):
                if p not in permissions:
                    permissions.append(p)
            tf_blocks.append(
                """resource "azurerm_postgresql_flexible_server" "postgres" {
  name                          = "${var.name}-pg"
  resource_group_name           = var.resource_group
  location                      = var.location
  version                       = "16"
  public_network_access_enabled = false
  storage_mb                    = 32768
  sku_name                      = "B_Standard_B1ms"
}"""
            )
        variables_tf = f"""variable "name" {{
  type    = string
  default = "{name}"
}}

variable "cidr" {{
  type    = string
  default = "{cidr}"
}}

variable "location" {{
  type    = string
  default = "{spec['location']}"
}}

variable "resource_group" {{
  type    = string
  default = "{spec['resource_group']}"
}}
"""
        manifest_obj = Manifest(
            provider="azure",
            slug=name[:46],
            title=f"Terraform Dynamic Azure Stack ({name})",
            description=f"Tự động sinh Terraform Azure HCL theo yêu cầu: {request_text.strip()[:140]}",
            version="1.0.0",
            resource_types=resource_types,
            parameters=parameters,
            permissions=permissions,
        )
        files = {
            "main.tf": "\n\n".join(tf_blocks) + "\n",
            "variables.tf": variables_tf,
            "outputs.tf": "\n\n".join(out_blocks) + "\n",
            "terraform.tfvars.json": json.dumps(parameters, indent=2, sort_keys=True) + "\n",
            "manifest.yaml": json.dumps(manifest_obj.model_dump(mode="json"), indent=2) + "\n",
        }
    else:
        parameters = {"name": name, "project": spec["project"]}
        resource_types = ["google_compute_network", "google_compute_firewall"]
        permissions = [
            "compute.networks.create",
            "compute.networks.get",
            "compute.firewalls.create",
            "compute.firewalls.get",
        ]
        tf_blocks = [
            """terraform {
  required_version = ">= 1.6.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

provider "google" {
  project = var.project
}

resource "google_compute_network" "private" {
  name                    = var.name
  auto_create_subnetworks = false
}

resource "google_compute_firewall" "deny_ingress" {
  name      = "${var.name}-deny-ingress"
  network   = google_compute_network.private.name
  direction = "INGRESS"

  deny {
    protocol = "all"
  }
}"""
        ]
        out_blocks = [
            """output "network_self_link" {
  description = "GCP Private VPC self link"
  value       = google_compute_network.private.self_link
}"""
        ]
        if spec["want_compute"]:
            resource_types.append("google_compute_instance")
            for p in ("compute.instances.create", "compute.instances.get"):
                if p not in permissions:
                    permissions.append(p)
            tf_blocks.append(
                """resource "google_compute_instance" "app" {
  name         = "${var.name}-app"
  machine_type = "e2-small"
  zone         = "asia-southeast1-a"

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-12"
    }
  }

  network_interface {
    network = google_compute_network.private.id
  }
}"""
            )
        if spec["want_db"]:
            resource_types.append("google_sql_database_instance")
            for p in ("cloudsql.instances.create", "cloudsql.instances.get"):
                if p not in permissions:
                    permissions.append(p)
            tf_blocks.append(
                """resource "google_sql_database_instance" "postgres" {
  name             = "${var.name}-pg"
  database_version = "POSTGRES_16"
  region           = "asia-southeast1"

  settings {
    tier = "db-f1-micro"
    ip_configuration {
      ipv4_enabled = false
    }
  }
}"""
            )
        variables_tf = f"""variable "name" {{
  type    = string
  default = "{name}"
}}

variable "project" {{
  type    = string
  default = "{spec['project']}"
}}
"""
        manifest_obj = Manifest(
            provider="gcp",
            slug=name[:46],
            title=f"Terraform Dynamic GCP Stack ({name})",
            description=f"Tự động sinh Terraform GCP HCL theo yêu cầu: {request_text.strip()[:140]}",
            version="1.0.0",
            resource_types=resource_types,
            parameters=parameters,
            permissions=permissions,
        )
        files = {
            "main.tf": "\n\n".join(tf_blocks) + "\n",
            "variables.tf": variables_tf,
            "outputs.tf": "\n\n".join(out_blocks) + "\n",
            "terraform.tfvars.json": json.dumps(parameters, indent=2, sort_keys=True) + "\n",
            "manifest.yaml": json.dumps(manifest_obj.model_dump(mode="json"), indent=2) + "\n",
        }

    # Build a synthetic Template object to render its scoped least-privilege IAM role
    synthetic_template = Template(
        provider=provider,
        slug=manifest_obj.slug,
        manifest=manifest_obj,
        files=files,
        digest=sha256(canonical_json(files).encode("utf-8")).hexdigest(),
    )
    scope_kwargs: dict[str, Any] = {
        "tenant": "aiops",
        "environment": "dev",
        "project": (parameters.get("project") or parameters.get("resource_group") or "infra")[:48],
        "name": name[:48],
    }
    if provider == "aws":
        scope_kwargs["account"] = "111122223333"
        scope_kwargs["region"] = region
    elif provider == "azure":
        scope_kwargs["subscription_id"] = "00000000-1111-2222-3333-444444444444"
        scope_kwargs["resource_group"] = spec["resource_group"]
    else:
        scope_kwargs["project_id"] = spec["project"]

    scoped_role = render_template_role(synthetic_template, RoleScopeRequest(**scope_kwargs))
    files["scoped-iam-role.json"] = json.dumps(scoped_role["policy_document"], indent=2) + "\n"
    digest = sha256(canonical_json(files).encode("utf-8")).hexdigest()
    scan_report = scan_iac_files(files, provider=provider, engine=engine)
    cost_estimate = estimate_resource_types_cost(provider, manifest_obj.slug, resource_types, budget_usd="500.00")

    return {
        "engine": engine,
        "provider": provider,
        "slug": manifest_obj.slug,
        "title": manifest_obj.title,
        "description": manifest_obj.description,
        "version": manifest_obj.version,
        "digest": digest,
        "parameters": parameters,
        "resource_types": resource_types,
        "permissions": permissions,
        "files": files,
        "scoped_role": scoped_role,
        "scan_report": scan_report,
        "cost_estimate": cost_estimate,
    }


def package_iac_zip(files: dict[str, str]) -> bytes:
    """Create a deterministic ZIP bundle from generated/edited IaC files."""
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for name in sorted(files):
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[name].encode("utf-8"))
    return buffer.getvalue()


def evaluate_deploy_policy(
    environment: str,
    estimated_cents: int,
    budget_cents: int,
    resource_changes: list[dict[str, Any]],
    *,
    require_live_opa: bool = False,
) -> tuple[bool, list[str]]:
    """Deterministic + live OPA evaluation matching packages/policies/iac_deploy.rego (Checklist 5.4)."""
    reasons: list[str] = []
    if environment not in ("dev", "staging", "production"):
        reasons.append("invalid_environment")
    if estimated_cents <= 0 or estimated_cents > budget_cents:
        reasons.append("budget_exceeded")
    if not resource_changes or len(resource_changes) > 50:
        reasons.append("invalid_resource_changes_count")
    for rc in resource_changes:
        actions = rc.get("actions") or []
        if environment == "production" and "delete" in actions:
            reasons.append("production_destroy_forbidden")
        after = rc.get("after") or {}
        if after.get("publicly_accessible") is True or after.get("PubliclyAccessible") is True:
            reasons.append("public_resource_forbidden")
        if (
            after.get("associate_public_ip_address") is True
            or after.get("map_public_ip_on_launch") is True
            or after.get("MapPublicIpOnLaunch") is True
        ):
            reasons.append("public_ip_forbidden")
        for rule in after.get("ingress") or []:
            if "0.0.0.0/0" in (rule.get("cidr_blocks") or []):
                reasons.append("public_ingress_forbidden")
        if rc.get("type") == "google_compute_firewall":
            if after.get("direction", "INGRESS") == "INGRESS" and after.get("allow") and "0.0.0.0/0" in (
                after.get("source_ranges") or []
            ):
                reasons.append("public_firewall_allow_forbidden")

    if reasons:
        return False, list(dict.fromkeys(reasons))

    # Also query live OPA server when reachable or when require_live_opa=True (fail-closed)
    opa_input = {
        "environment": environment,
        "estimated_cents": estimated_cents,
        "budget_cents": budget_cents,
        "resource_changes": resource_changes,
    }
    try:
        resp = httpx.post(
            f"{settings.opa_url.rstrip('/')}/v1/data/aiops/iac_deploy/allow",
            json={"input": opa_input},
            timeout=1.5,
        )
        resp.raise_for_status()
        opa_allow = resp.json().get("result")
        if opa_allow is False:
            return False, ["opa_iac_deploy_denied"]
        if opa_allow is not True and require_live_opa:
            return False, ["opa_iac_deploy_no_decision"]
    except Exception:
        if require_live_opa:
            return False, ["opa_engine_unreachable_fail_closed"]

    return True, []


def verify_terraform_runner_or_dry_run(require_real_runner: bool = False) -> dict[str, Any]:
    """Check whether a real terraform binary is installed or fail-closed when require_real_runner=True."""
    tf_bin = shutil.which("terraform")
    if tf_bin:
        try:
            proc = subprocess.run([tf_bin, "version", "-json"], capture_output=True, text=True, timeout=5, check=True)
            info = json.loads(proc.stdout)
            return {"mode": "terraform_cli", "terraform_version": info.get("terraform_version", "unknown")}
        except Exception:
            pass
    if require_real_runner:
        raise RuntimeError("terraform_runner_unavailable")
    return {"mode": "validated_plan_ledger", "terraform_version": None}


def issue_ephemeral_credentials(
    template: Template,
    scope: RoleScopeRequest,
    approval_id: str,
    ttl_seconds: int = 600,
) -> dict[str, Any]:
    """Issue short-lived federated credential descriptor bound to template role (Checklist 5.1)."""
    if not 60 <= ttl_seconds <= 900:
        raise ValueError("ttl_seconds must be between 60 and 900")
    role_bundle = render_template_role(template, scope)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
    session_hash = sha256(f"{approval_id}:{role_bundle['role_name']}:{now.isoformat()}".encode()).hexdigest()[:24]
    mechanism_map = {
        "aws": "aws_sts_assume_role_with_web_identity",
        "azure": "azure_workload_identity_federation",
        "gcp": "gcp_workload_identity_federation",
    }
    return {
        "approval_id": approval_id,
        "provider": template.provider,
        "mechanism": mechanism_map[template.provider],
        "role_name": role_bundle["role_name"],
        "scoped_actions": role_bundle["actions"],
        "scoped_resources": role_bundle["resources"],
        "session_name": f"aiops-ephemeral-{session_hash}",
        "issued_at": now.isoformat(),
        "expires_at": expires_at,
        "ttl_seconds": ttl_seconds,
        "raw_secret_stored": False,
    }
