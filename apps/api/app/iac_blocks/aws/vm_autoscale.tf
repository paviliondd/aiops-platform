variable "app_count" {
  description = "Minimum number of servers."
  type        = number
}

variable "app_max" {
  description = "Maximum number of servers."
  type        = number
}

resource "aws_launch_template" "app" {
  name_prefix            = "${var.name}-app-"
  image_id               = data.aws_ssm_parameter.image.value
  instance_type          = var.instance_type
  update_default_version = true
  ebs_optimized          = true
  user_data              = base64encode(local.startup)

  iam_instance_profile {
    arn = aws_iam_instance_profile.app.arn
  }

  network_interfaces {
    associate_public_ip_address = false
    security_groups             = [local.app_sg]
  }

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  monitoring {
    enabled = true
  }

  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      encrypted   = true
      kms_key_id  = aws_kms_key.main.arn
      volume_type = "gp3"
      volume_size = 30
    }
  }
}

resource "aws_iam_service_linked_role" "autoscaling" {
  aws_service_name = "autoscaling.amazonaws.com"
  custom_suffix    = var.name
}

# Auto Scaling starts servers itself, so its role must be able to use the disk encryption key.
resource "aws_kms_grant" "autoscaling" {
  name              = "${var.name}-autoscaling"
  key_id            = aws_kms_key.main.key_id
  grantee_principal = aws_iam_service_linked_role.autoscaling.arn
  operations        = ["Encrypt", "Decrypt", "ReEncryptFrom", "ReEncryptTo", "GenerateDataKeyWithoutPlaintext", "DescribeKey", "CreateGrant"]
}

resource "aws_autoscaling_group" "app" {
  name                      = "${var.name}-app"
  min_size                  = var.app_count
  max_size                  = var.app_max
  vpc_zone_identifier       = [for subnet in aws_subnet.app : subnet.id]
  service_linked_role_arn   = aws_iam_service_linked_role.autoscaling.arn
  health_check_grace_period = 180
  health_check_type         = local.app_health_check
  target_group_arns         = local.app_target_groups

  launch_template {
    id      = aws_launch_template.app.id
    version = aws_launch_template.app.latest_version
  }

  instance_refresh {
    strategy = "Rolling"
    preferences {
      min_healthy_percentage = 90
    }
  }

  tag {
    key                 = "Name"
    value               = "${var.name}-app"
    propagate_at_launch = true
  }

  depends_on = [aws_kms_grant.autoscaling, aws_vpc_endpoint.s3]
}

resource "aws_autoscaling_policy" "cpu" {
  name                   = "${var.name}-cpu"
  autoscaling_group_name = aws_autoscaling_group.app.name
  policy_type            = "TargetTrackingScaling"
  target_tracking_configuration {
    target_value = 60
    predefined_metric_specification {
      predefined_metric_type = "ASGAverageCPUUtilization"
    }
  }
}
