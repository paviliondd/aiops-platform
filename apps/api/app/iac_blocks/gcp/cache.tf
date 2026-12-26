variable "cache_gb" {
  type = number
}

resource "google_redis_instance" "main" {
  name                    = var.name
  region                  = var.region
  tier                    = local.production ? "STANDARD_HA" : "BASIC"
  memory_size_gb          = var.cache_gb
  redis_version           = "REDIS_7_2"
  authorized_network      = google_compute_network.main.id
  connect_mode            = "PRIVATE_SERVICE_ACCESS"
  auth_enabled            = true
  transit_encryption_mode = "SERVER_AUTHENTICATION"
  depends_on              = [google_service_networking_connection.main]
}

output "cache_endpoint" {
  value = "${google_redis_instance.main.host}:${google_redis_instance.main.port}"
}
