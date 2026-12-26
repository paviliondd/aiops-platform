data "aws_iam_policy_document" "ec2_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "app" {
  name                 = "${var.name}-app"
  description          = "Identity of the application servers"
  assume_role_policy   = data.aws_iam_policy_document.ec2_trust.json
  permissions_boundary = var.permissions_boundary
}

# Only what Session Manager needs. The AWS managed policy also allows reading every parameter in the account.
data "aws_iam_policy_document" "session" {
  statement {
    actions = [
      "ssm:UpdateInstanceInformation",
      "ssmmessages:CreateControlChannel",
      "ssmmessages:CreateDataChannel",
      "ssmmessages:OpenControlChannel",
      "ssmmessages:OpenDataChannel",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "session" {
  name   = "session-manager"
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.session.json
}

resource "aws_iam_instance_profile" "app" {
  name = "${var.name}-app"
  role = aws_iam_role.app.name
}

variable "instance_type" {
  type = string
}

data "aws_ssm_parameter" "image" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-${local.arm ? "arm64" : "x86_64"}"
}

locals {
  arm = can(regex("^(t4g|[cmr][6-8]g)", var.instance_type))
  # Replace this with your own start-up script. It serves a health page so the load balancer has a target.
  startup = <<-EOT
    #!/bin/bash
    set -euo pipefail
    mkdir -p /srv/app
    echo ok > /srv/app/health
    cat > /etc/systemd/system/app.service <<'UNIT'
    [Unit]
    After=network-online.target
    [Service]
    ExecStart=/usr/bin/python3 -m http.server ${var.app_port} --directory /srv/app
    DynamicUser=yes
    ProtectSystem=strict
    Restart=always
    [Install]
    WantedBy=multi-user.target
    UNIT
    systemctl daemon-reload
    systemctl enable --now app
  EOT
}
