variable "app_count" {
  description = "Number of servers, placed in the zones in turn."
  type        = number
}

locals {
  servers = { for i in range(var.app_count) : format("%02d", i + 1) => local.azs[i % length(local.azs)] }
}

resource "aws_instance" "app" {
  for_each                    = local.servers
  ami                         = data.aws_ssm_parameter.image.value
  instance_type               = var.instance_type
  subnet_id                   = aws_subnet.app[each.value].id
  vpc_security_group_ids      = [local.app_sg]
  iam_instance_profile        = aws_iam_instance_profile.app.name
  associate_public_ip_address = false
  ebs_optimized               = true
  monitoring                  = true
  disable_api_termination     = local.production
  user_data                   = local.startup
  user_data_replace_on_change = true

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    encrypted   = true
    kms_key_id  = aws_kms_key.main.arn
    volume_type = "gp3"
    volume_size = 30
  }

  tags = { Name = "${var.name}-app-${each.key}" }

  lifecycle {
    # A new base image must not replace every server during an unrelated change.
    ignore_changes = [ami]
  }

  depends_on = [aws_vpc_endpoint.s3]
}

output "server_ids" {
  description = "Open a shell with: aws ssm start-session --target <id>"
  value       = { for name, server in aws_instance.app : name => server.id }
}
