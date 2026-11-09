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
