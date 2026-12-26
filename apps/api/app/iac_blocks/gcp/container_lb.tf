resource "google_compute_region_network_endpoint_group" "app" {
  name                  = "${var.name}-app"
  region                = var.region
  network_endpoint_type = "SERVERLESS"
  cloud_run {
    service = google_cloud_run_v2_service.app.name
  }
}
