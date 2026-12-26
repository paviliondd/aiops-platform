# Run once by an account administrator: state storage and the two identities the pipeline uses.
# There is no long-lived access key: GitHub proves its identity with a short-lived token.
terraform {
  required_version = ">= 1.11.0, < 2.0.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.100"
    }
  }
}

provider "aws" {
  region = var.region
}

variable "name" {
  type = string
}

variable "region" {
  type = string
}

variable "github_repository" {
  description = "Repository allowed to deploy, as owner/name."
  type        = string
  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repository))
    error_message = "Use owner/name."
  }
}

variable "create_github_provider" {
  description = "Set to false when this account already trusts GitHub Actions."
  type        = bool
  default     = true
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  account  = data.aws_caller_identity.current.account_id
  arn      = "arn:${data.aws_partition.current.partition}"
  provider = "${local.arn}:iam::${local.account}:oidc-provider/token.actions.githubusercontent.com"
  # Only the services this design uses.
  services = __SERVICES__
  runtime  = __RUNTIME__
  managed  = __MANAGED__
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_github_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_kms_key" "state" {
  description         = "${var.name} Terraform state"
  enable_key_rotation = true
}

resource "aws_s3_bucket" "state" {
  bucket_prefix = "${var.name}-tfstate-"
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    bucket_key_enabled = true
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.state.arn
    }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "state_bucket" {
  statement {
    sid       = "EncryptedTransportOnly"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "state" {
  bucket     = aws_s3_bucket.state.id
  policy     = data.aws_iam_policy_document.state_bucket.json
  depends_on = [aws_s3_bucket_public_access_block.state]
}

# Whatever a role of the stack is given, it can never do more than this.
data "aws_iam_policy_document" "boundary" {
  statement {
    sid       = "RuntimeServicesOnly"
    actions   = local.runtime
    resources = ["*"]
  }
  statement {
    sid       = "NeverChangeAccess"
    effect    = "Deny"
    actions   = ["iam:*", "organizations:*", "account:*"]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "boundary" {
  name        = "${var.name}-boundary"
  description = "Upper limit for every role of ${var.name}"
  policy      = data.aws_iam_policy_document.boundary.json
}

# Plan runs for pull requests, so it can only read. Apply runs only in the protected "production" environment.
data "aws_iam_policy_document" "trust" {
  for_each = { plan = ["repo:${var.github_repository}:pull_request", "repo:${var.github_repository}:ref:refs/heads/main"], apply = ["repo:${var.github_repository}:environment:production"] }
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.provider]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = each.value
    }
  }
}

resource "aws_iam_role" "pipeline" {
  for_each             = data.aws_iam_policy_document.trust
  name                 = "${var.name}-pipeline-${each.key}"
  assume_role_policy   = each.value.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "state" {
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.state.arn]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.state.arn}/${var.name}/*"]
  }
  statement {
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [aws_kms_key.state.arn]
  }
}

resource "aws_iam_role_policy" "state" {
  for_each = aws_iam_role.pipeline
  name     = "terraform-state"
  role     = each.value.id
  policy   = data.aws_iam_policy_document.state.json
}

data "aws_iam_policy_document" "read" {
  statement {
    sid       = "ReadConfiguration"
    actions   = concat(flatten([for s in local.services : ["${s}:Describe*", "${s}:List*", "${s}:GetBucket*", "${s}:GetKey*"]]), ["iam:GetRole", "iam:GetRolePolicy", "iam:GetInstanceProfile", "iam:List*", "logs:List*", "logs:Describe*", "ssm:GetParameter", "ec2:GetManagedPrefixListEntries", "wafv2:Get*", "route53:Get*", "sqs:GetQueueAttributes", "ecr:GetLifecyclePolicy", "ecr:GetRepositoryPolicy", "s3:GetEncryptionConfiguration", "s3:GetLifecycleConfiguration", "s3:GetAccelerateConfiguration", "s3:GetReplicationConfiguration"])
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "read" {
  for_each = aws_iam_role.pipeline
  name     = "read-configuration"
  role     = each.value.id
  policy   = data.aws_iam_policy_document.read.json
}

data "aws_iam_policy_document" "apply" {
  statement {
    sid       = "ServicesOfThisDesign"
    actions   = [for s in setsubtract(local.services, ["s3", "route53"]) : "${s}:*"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestedRegion"
      values   = [var.region]
    }
  }
  statement {
    sid       = "OwnBuckets"
    actions   = ["s3:*"]
    resources = ["${local.arn}:s3:::${var.name}-data-*", "${local.arn}:s3:::${var.name}-logs-*"]
  }
  dynamic "statement" {
    for_each = contains(local.services, "route53") ? [1] : []
    content {
      sid       = "DnsRecords"
      actions   = ["route53:ChangeResourceRecordSets"]
      resources = ["${local.arn}:route53:::hostedzone/*"]
    }
  }
  statement {
    sid       = "CreateRolesOnlyInsideTheBoundary"
    actions   = ["iam:CreateRole", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:PutRolePermissionsBoundary"]
    resources = ["${local.arn}:iam::${local.account}:role/${var.name}-*"]
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [aws_iam_policy.boundary.arn]
    }
  }
  statement {
    sid       = "AttachOnlyTheseAwsPolicies"
    actions   = ["iam:AttachRolePolicy", "iam:DetachRolePolicy"]
    resources = ["${local.arn}:iam::${local.account}:role/${var.name}-*"]
    condition {
      test     = "ArnEquals"
      variable = "iam:PolicyARN"
      values   = [for p in local.managed : "${local.arn}:iam::aws:policy/${p}"]
    }
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [aws_iam_policy.boundary.arn]
    }
  }
  statement {
    sid       = "ManageOwnRoles"
    actions   = ["iam:DeleteRole", "iam:TagRole", "iam:UntagRole", "iam:UpdateAssumeRolePolicy", "iam:CreateInstanceProfile", "iam:DeleteInstanceProfile", "iam:AddRoleToInstanceProfile", "iam:RemoveRoleFromInstanceProfile", "iam:TagInstanceProfile"]
    resources = ["${local.arn}:iam::${local.account}:role/${var.name}-*", "${local.arn}:iam::${local.account}:instance-profile/${var.name}-*"]
  }
  statement {
    sid       = "HandOwnRolesToAwsServices"
    actions   = ["iam:PassRole"]
    resources = ["${local.arn}:iam::${local.account}:role/${var.name}-*"]
    condition {
      test     = "StringLike"
      variable = "iam:PassedToService"
      values   = ["*.amazonaws.com"]
    }
  }
  statement {
    sid       = "ServiceLinkedRoles"
    actions   = ["iam:CreateServiceLinkedRole", "iam:DeleteServiceLinkedRole", "iam:GetServiceLinkedRoleDeletionStatus"]
    resources = ["${local.arn}:iam::${local.account}:role/aws-service-role/*"]
  }
  statement {
    sid       = "NeverTouchThePipeline"
    effect    = "Deny"
    actions   = ["iam:*"]
    resources = ["${local.arn}:iam::${local.account}:role/${var.name}-pipeline-*", aws_iam_policy.boundary.arn]
  }
}

resource "aws_iam_policy" "apply" {
  name   = "${var.name}-pipeline-apply"
  policy = data.aws_iam_policy_document.apply.json
}

resource "aws_iam_role_policy_attachment" "apply" {
  role       = aws_iam_role.pipeline["apply"].name
  policy_arn = aws_iam_policy.apply.arn
}

output "github_variables" {
  description = "Save these as repository variables (not secrets)."
  value = {
    AWS_REGION               = var.region
    AWS_PLAN_ROLE            = aws_iam_role.pipeline["plan"].arn
    AWS_APPLY_ROLE           = aws_iam_role.pipeline["apply"].arn
    STATE_BUCKET             = aws_s3_bucket.state.id
    AWS_PERMISSIONS_BOUNDARY = aws_iam_policy.boundary.arn
  }
}
