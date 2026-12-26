# Private access to AWS services, so servers need no route to the internet.
resource "aws_security_group" "endpoints" {
  name        = "${var.name}-endpoints"
  description = "AWS service endpoints"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "endpoints_from_app" {
  security_group_id            = aws_security_group.endpoints.id
  description                  = "HTTPS from the application only"
  referenced_security_group_id = local.app_sg
  from_port                    = 443
  to_port                      = 443
  ip_protocol                  = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "app_to_endpoints" {
  security_group_id            = local.app_sg
  description                  = "HTTPS to AWS service endpoints"
  referenced_security_group_id = aws_security_group.endpoints.id
  from_port                    = 443
  to_port                      = 443
  ip_protocol                  = "tcp"
}

data "aws_iam_policy_document" "endpoints" {
  statement {
    sid       = "OnlyThisAccount"
    actions   = ["ecr:*", "logs:*", "secretsmanager:*", "sqs:*", "ssm:*", "ssmmessages:*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["*"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_vpc_endpoint" "service" {
  for_each            = local.endpoint_services
  vpc_id              = aws_vpc.main.id
  service_name        = "com.amazonaws.${var.region}.${each.value}"
  vpc_endpoint_type   = "Interface"
  private_dns_enabled = true
  security_group_ids  = [aws_security_group.endpoints.id]
  # Outside production one zone is enough and halves the endpoint cost.
  subnet_ids = [for az in(local.production ? local.azs : slice(local.azs, 0, 1)) : aws_subnet.app[az].id]
  policy     = data.aws_iam_policy_document.endpoints.json
  tags       = { Name = "${var.name}-${each.value}" }
}
