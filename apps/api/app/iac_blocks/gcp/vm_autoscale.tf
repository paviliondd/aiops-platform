variable "app_max" {
  description = "Maximum number of servers."
  type        = number
}

resource "google_compute_region_autoscaler" "app" {
  name   = "${var.name}-app"
  region = var.region
  target = google_compute_region_instance_group_manager.app.id
  autoscaling_policy {
    min_replicas    = var.app_count
    max_replicas    = var.app_max
    cooldown_period = 90
    cpu_utilization {
      target = 0.6
    }
  }
}
