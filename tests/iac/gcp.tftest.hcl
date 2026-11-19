mock_provider "google" {}

variables {
  name = "aiops-private"
  project = "aiops-sandbox"
}

run "private_network" {
  command = plan

  assert {
    condition     = !google_compute_network.private.auto_create_subnetworks
    error_message = "google_compute_network must match the private network contract."
  }

  assert {
    condition     = google_compute_firewall.deny_all_ingress.direction == "INGRESS" && length(google_compute_firewall.deny_all_ingress.deny) == 1
    error_message = "google_compute_firewall must deny default ingress."
  }
}
