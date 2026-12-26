variable "app_port" {
  type = number
}

variable "app_count" {
  description = "Containers that always run."
  type        = number
}

variable "app_max" {
  type = number
}

variable "task_cpu" {
  type = string
}

variable "task_memory" {
  type = string
}

variable "image_tag" {
  description = "Tag to run. Push the image to the repository in the outputs first."
  type        = string
  validation {
    condition     = var.image_tag != "latest"
    error_message = "Use a version tag or commit id, not latest."
  }
}

resource "google_artifact_registry_repository" "app" {
  repository_id = var.name
  location      = var.region
  format        = "DOCKER"
  docker_config {
    immutable_tags = true
  }
  vulnerability_scanning_config {
    enablement_config = "INHERITED"
  }
  depends_on = [google_project_service.main]
}

resource "google_cloud_run_v2_service" "app" {
  name                 = var.name
  location             = var.region
  deletion_protection  = local.production
  ingress              = local.app_ingress
  invoker_iam_disabled = local.app_public

  template {
    service_account       = google_service_account.app.email
    execution_environment = "EXECUTION_ENVIRONMENT_GEN2"
    scaling {
      min_instance_count = var.app_count
      max_instance_count = var.app_max
    }
    vpc_access {
      egress = "ALL_TRAFFIC"
      network_interfaces {
        network    = google_compute_network.main.id
        subnetwork = google_compute_subnetwork.app.id
      }
    }
    containers {
      image = "${var.region}-docker.pkg.dev/${var.project}/${google_artifact_registry_repository.app.repository_id}/app:${var.image_tag}"
      ports {
        container_port = var.app_port
      }
      resources {
        limits            = { cpu = var.task_cpu, memory = var.task_memory }
        cpu_idle          = true
        startup_cpu_boost = true
      }
      liveness_probe {
        http_get {
          path = "/health"
        }
      }
    }
  }
}

output "image_repository" {
  value = "${var.region}-docker.pkg.dev/${var.project}/${google_artifact_registry_repository.app.repository_id}/app"
}
