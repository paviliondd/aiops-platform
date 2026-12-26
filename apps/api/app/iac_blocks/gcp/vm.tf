variable "app_port" {
  description = "Port the application listens on."
  type        = number
}

variable "app_count" {
  description = "Number of servers that always run."
  type        = number
}

variable "machine_type" {
  type = string
}

resource "google_compute_firewall" "iap_ssh" {
  name                    = "${var.name}-iap-ssh"
  description             = "SSH through Identity-Aware Proxy only. Google checks the caller's identity first."
  network                 = google_compute_network.main.id
  direction               = "INGRESS"
  priority                = 1000
  source_ranges           = ["35.235.240.0/20"]
  target_service_accounts = [google_service_account.app.email]
  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
  log_config {
    metadata = "INCLUDE_ALL_METADATA"
  }
}

resource "google_compute_firewall" "health" {
  name                    = "${var.name}-from-google-lb"
  description             = "Google load balancers and health checks"
  network                 = google_compute_network.main.id
  direction               = "INGRESS"
  priority                = 1000
  source_ranges           = ["130.211.0.0/22", "35.191.0.0/16"]
  target_service_accounts = [google_service_account.app.email]
  allow {
    protocol = "tcp"
    ports    = [tostring(var.app_port)]
  }
}

resource "google_compute_region_instance_template" "app" {
  name_prefix  = "${var.name}-"
  region       = var.region
  machine_type = var.machine_type

  disk {
    source_image = "debian-cloud/debian-12"
    boot         = true
    auto_delete  = true
    disk_type    = "pd-balanced"
    disk_size_gb = 30
  }

  # No access_config block, so the servers have no public address.
  network_interface {
    subnetwork = google_compute_subnetwork.app.id
  }

  service_account {
    email  = google_service_account.app.email
    scopes = ["cloud-platform"]
  }

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  metadata = {
    enable-oslogin         = "TRUE"
    block-project-ssh-keys = "TRUE"
    serial-port-enable     = "FALSE"
    # Replace this with your own start-up script. It serves a health page so the load balancer has a target.
    startup-script = <<-EOT
      #!/bin/bash
      set -euo pipefail
      mkdir -p /srv/app
      echo ok > /srv/app/health
      cat > /etc/systemd/system/app.service <<'UNIT'
      [Unit]
      After=network-online.target
      [Service]
      ExecStart=/usr/bin/python3 -m http.server ${var.app_port} --directory /srv/app
      DynamicUser=yes
      ProtectSystem=strict
      Restart=always
      [Install]
      WantedBy=multi-user.target
      UNIT
      systemctl daemon-reload
      systemctl enable --now app
    EOT
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "google_compute_health_check" "app" {
  name                = "${var.name}-app"
  check_interval_sec  = 15
  timeout_sec         = 5
  healthy_threshold   = 2
  unhealthy_threshold = 3
  http_health_check {
    port         = var.app_port
    request_path = "/health"
  }
  log_config {
    enable = true
  }
  depends_on = [google_project_service.main]
}

resource "google_compute_region_instance_group_manager" "app" {
  name                      = "${var.name}-app"
  region                    = var.region
  base_instance_name        = "${var.name}-app"
  distribution_policy_zones = local.zones
  #if scaled
  #else
  target_size               = var.app_count
  #endif

  version {
    instance_template = google_compute_region_instance_template.app.self_link
  }

  named_port {
    name = "http"
    port = var.app_port
  }

  auto_healing_policies {
    health_check      = google_compute_health_check.app.id
    initial_delay_sec = 180
  }

  update_policy {
    type                         = "PROACTIVE"
    minimal_action               = "REPLACE"
    max_surge_fixed              = length(local.zones)
    max_unavailable_fixed        = 0
    instance_redistribution_type = "PROACTIVE"
  }
}
