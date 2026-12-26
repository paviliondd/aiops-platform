variable "cidr" {
  description = "Private address range of the VPC."
  type        = string
  validation {
    condition     = can(cidrhost(var.cidr, 0)) && tonumber(split("/", var.cidr)[1]) <= 20
    error_message = "Use a private range of /20 or larger."
  }
}

variable "zones" {
  description = "Number of availability zones to spread across."
  type        = number
  validation {
    condition     = var.zones >= 1 && var.zones <= 3
    error_message = "Use 1 to 3 zones."
  }
}

data "aws_availability_zones" "available" {
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  azs = slice(data.aws_availability_zones.available.names, 0, var.zones)
  # Sixteen equal ranges: 0-2 public, 4-6 application, 8-10 data.
  public_ranges = { for i, az in local.azs : az => cidrsubnet(var.cidr, 4, i) }
  app_ranges    = { for i, az in local.azs : az => cidrsubnet(var.cidr, 4, i + 4) }
}

resource "aws_vpc" "main" {
  cidr_block           = var.cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = var.name }
}

# The default security group allows nothing, so a resource without an explicit group is isolated.
resource "aws_default_security_group" "locked" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${var.name}-default-locked" }
}

resource "aws_subnet" "app" {
  for_each                = local.app_ranges
  vpc_id                  = aws_vpc.main.id
  availability_zone       = each.key
  cidr_block              = each.value
  map_public_ip_on_launch = false
  #if kubernetes
  tags                    = { Name = "${var.name}-app-${each.key}", Tier = "application", "kubernetes.io/role/internal-elb" = "1" }
  #else
  tags                    = { Name = "${var.name}-app-${each.key}", Tier = "application" }
  #endif
}

resource "aws_route_table" "app" {
  for_each = local.app_ranges
  vpc_id   = aws_vpc.main.id
  tags     = { Name = "${var.name}-app-${each.key}" }
}

resource "aws_route_table_association" "app" {
  for_each       = local.app_ranges
  subnet_id      = aws_subnet.app[each.key].id
  route_table_id = aws_route_table.app[each.key].id
}

resource "aws_cloudwatch_log_group" "flow" {
  name              = "/${var.name}/vpc-flow"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.main.arn
}

data "aws_iam_policy_document" "flow_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["vpc-flow-logs.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

data "aws_iam_policy_document" "flow" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = ["${aws_cloudwatch_log_group.flow.arn}:*"]
  }
}

resource "aws_iam_role" "flow" {
  name                 = "${var.name}-vpc-flow"
  assume_role_policy   = data.aws_iam_policy_document.flow_trust.json
  permissions_boundary = var.permissions_boundary
}

resource "aws_iam_role_policy" "flow" {
  name   = "write-own-log-group"
  role   = aws_iam_role.flow.id
  policy = data.aws_iam_policy_document.flow.json
}

resource "aws_flow_log" "main" {
  vpc_id          = aws_vpc.main.id
  traffic_type    = "ALL"
  log_destination = aws_cloudwatch_log_group.flow.arn
  iam_role_arn    = aws_iam_role.flow.arn
}

output "vpc_id" {
  value = aws_vpc.main.id
}
