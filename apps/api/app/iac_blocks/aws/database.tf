variable "db_engine" {
  description = "postgres or mysql"
  type        = string
}

variable "db_instance_class" {
  type = string
}

variable "db_storage_gb" {
  type = number
}

variable "db_multi_az" {
  description = "Keep a standby in another zone."
  type        = bool
}

locals {
  db = {
    postgres = { version = "16", family = "postgres16", port = 5432, tls = "rds.force_ssl", logs = ["postgresql", "upgrade"] }
    mysql    = { version = "8.4", family = "mysql8.4", port = 3306, tls = "require_secure_transport", logs = ["error", "slowquery"] }
  }[var.db_engine]
  # AWS does not offer Performance Insights for MySQL on the smallest classes.
  db_insights = !(var.db_engine == "mysql" && can(regex("^db\\.t[34]g?\\.(micro|small)$", var.db_instance_class)))
}

resource "aws_security_group" "db" {
  name        = "${var.name}-db"
  description = "Database"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "${var.name}-db" }
}

resource "aws_vpc_security_group_ingress_rule" "db_from_app" {
  security_group_id            = aws_security_group.db.id
  description                  = "Only the application may reach the database"
  referenced_security_group_id = local.app_sg
  from_port                    = local.db.port
  to_port                      = local.db.port
  ip_protocol                  = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "app_to_db" {
  security_group_id            = local.app_sg
  description                  = "Database"
  referenced_security_group_id = aws_security_group.db.id
  from_port                    = local.db.port
  to_port                      = local.db.port
  ip_protocol                  = "tcp"
}

resource "aws_db_subnet_group" "main" {
  name       = var.name
  subnet_ids = [for subnet in aws_subnet.data : subnet.id]
}

resource "aws_db_parameter_group" "main" {
  name_prefix = "${var.name}-"
  family      = local.db.family

  parameter {
    name  = local.db.tls
    value = "1"
  }

  dynamic "parameter" {
    for_each = var.db_engine == "postgres" ? { log_statement = "ddl", log_min_duration_statement = "1000" } : { slow_query_log = "1", long_query_time = "1" }
    content {
      name  = parameter.key
      value = parameter.value
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

data "aws_iam_policy_document" "rds_monitoring_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["monitoring.rds.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "rds_monitoring" {
  name                 = "${var.name}-db-monitoring"
  assume_role_policy   = data.aws_iam_policy_document.rds_monitoring_trust.json
  permissions_boundary = var.permissions_boundary
}

resource "aws_iam_role_policy_attachment" "rds_monitoring" {
  role       = aws_iam_role.rds_monitoring.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/service-role/AmazonRDSEnhancedMonitoringRole"
}

resource "aws_db_instance" "main" {
  identifier            = var.name
  engine                = var.db_engine
  engine_version        = local.db.version
  instance_class        = var.db_instance_class
  allocated_storage     = var.db_storage_gb
  max_allocated_storage = var.db_storage_gb * 5
  storage_type          = "gp3"
  storage_encrypted     = true
  kms_key_id            = aws_kms_key.main.arn

  db_name                             = "app"
  username                            = "dbadmin"
  manage_master_user_password         = true # AWS creates and rotates it; it never appears in state
  master_user_secret_kms_key_id       = aws_kms_key.main.arn
  iam_database_authentication_enabled = true

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.db.id]
  parameter_group_name   = aws_db_parameter_group.main.name
  publicly_accessible    = false
  multi_az               = var.db_multi_az

  backup_retention_period   = local.production ? 30 : 7
  copy_tags_to_snapshot     = true
  deletion_protection       = true
  skip_final_snapshot       = false
  final_snapshot_identifier = "${var.name}-final"

  auto_minor_version_upgrade      = true
  enabled_cloudwatch_logs_exports = local.db.logs
  monitoring_interval             = 60
  monitoring_role_arn             = aws_iam_role.rds_monitoring.arn
  performance_insights_enabled    = local.db_insights
  performance_insights_kms_key_id = local.db_insights ? aws_kms_key.main.arn : null
}

output "database_endpoint" {
  value = aws_db_instance.main.endpoint
}

output "database_secret_arn" {
  description = "Secrets Manager entry with the generated password."
  value       = aws_db_instance.main.master_user_secret[0].secret_arn
}
