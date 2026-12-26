variable "db_engine" {
  description = "postgres or mysql"
  type        = string
}

variable "db_tier" {
  type = string
}

variable "db_storage_gb" {
  type = number
}

variable "db_multi_zone" {
  description = "Keep a standby in another zone."
  type        = bool
}

resource "google_sql_database_instance" "main" {
  name                = "${var.name}-${random_string.suffix.result}"
  region              = var.region
  database_version    = var.db_engine == "postgres" ? "POSTGRES_16" : "MYSQL_8_4"
  deletion_protection = true

  settings {
    tier                        = var.db_tier
    edition                     = "ENTERPRISE"
    availability_type           = var.db_multi_zone ? "REGIONAL" : "ZONAL"
    disk_type                   = "PD_SSD"
    disk_size                   = var.db_storage_gb
    disk_autoresize             = true
    deletion_protection_enabled = true

    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.main.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = var.db_engine == "postgres"
      binary_log_enabled             = var.db_engine == "mysql"
      transaction_log_retention_days = 7
      backup_retention_settings {
        retained_backups = local.production ? 30 : 7
      }
    }

    insights_config {
      query_insights_enabled = true
    }

    #if postgres
    database_flags {
      name  = "cloudsql.iam_authentication"
      value = "on"
    }
    database_flags {
      name  = "cloudsql.enable_pgaudit"
      value = "on"
    }
    database_flags {
      name  = "pgaudit.log"
      value = "ddl"
    }
    database_flags {
      name  = "log_connections"
      value = "on"
    }
    database_flags {
      name  = "log_disconnections"
      value = "on"
    }
    database_flags {
      name  = "log_checkpoints"
      value = "on"
    }
    database_flags {
      name  = "log_lock_waits"
      value = "on"
    }
    database_flags {
      name  = "log_hostname"
      value = "on"
    }
    database_flags {
      name  = "log_statement"
      value = "ddl"
    }
    database_flags {
      name  = "log_min_messages"
      value = "warning"
    }
    database_flags {
      name  = "log_min_error_statement"
      value = "error"
    }
    database_flags {
      name  = "log_min_duration_statement"
      value = "1000"
    }
    #else
    database_flags {
      name  = "cloudsql_iam_authentication"
      value = "on"
    }
    database_flags {
      name  = "local_infile"
      value = "off"
    }
    database_flags {
      name  = "skip_show_database"
      value = "on"
    }
    database_flags {
      name  = "slow_query_log"
      value = "on"
    }
    #endif
  }

  depends_on = [google_service_networking_connection.main]
}

resource "google_sql_database" "app" {
  name     = "app"
  instance = google_sql_database_instance.main.name
}

output "database_connection_name" {
  value = google_sql_database_instance.main.connection_name
}
