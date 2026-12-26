# Private link to Google-managed databases. They get no public address.
resource "google_compute_global_address" "services" {
  name          = "${var.name}-services"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  address       = cidrhost(cidrsubnet(var.cidr, 2, 1), 0)
  prefix_length = tonumber(split("/", var.cidr)[1]) + 2
  network       = google_compute_network.main.id
}

resource "google_service_networking_connection" "main" {
  network                 = google_compute_network.main.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.services.name]
}

resource "google_compute_firewall" "data_out" {
  name               = "${var.name}-data-out"
  description        = "Databases and cache only"
  network            = google_compute_network.main.id
  direction          = "EGRESS"
  priority           = 1000
  destination_ranges = [cidrsubnet(var.cidr, 2, 1)]
  allow {
    protocol = "tcp"
    ports    = ["3306", "3307", "5432", "6378"]
  }
}
