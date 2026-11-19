terraform {
  required_version = "~> 1.11.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "= 6.42.0"
    }
  }
}

provider "google" {
  project = var.project
}

resource "google_compute_network" "private" {
  name                    = var.name
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"
}

resource "google_compute_firewall" "deny_all_ingress" {
  name      = "${var.name}-deny-ingress"
  network   = google_compute_network.private.name
  direction = "INGRESS"
  priority  = 65534

  deny {
    protocol = "all"
  }

  source_ranges = ["0.0.0.0/0"]
}
