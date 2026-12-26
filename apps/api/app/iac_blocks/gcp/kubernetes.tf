variable "node_type" {
  type = string
}

variable "node_count" {
  description = "Minimum number of nodes over all zones."
  type        = number
}

variable "node_max" {
  type = number
}

resource "google_service_account" "node" {
  account_id   = "${var.name}-node"
  display_name = "${var.name} Kubernetes nodes"
  depends_on   = [google_project_service.main]
}

resource "google_project_iam_member" "node" {
  for_each = toset(["roles/container.defaultNodeServiceAccount", "roles/artifactregistry.reader"])
  project  = var.project
  role     = each.key
  member   = google_service_account.node.member
}

# Nodes and API server have private addresses only. Google IAM protects the DNS name used by kubectl.
resource "google_container_cluster" "main" {
  name                        = var.name
  location                    = var.region
  node_locations              = local.zones
  network                     = google_compute_network.main.id
  subnetwork                  = google_compute_subnetwork.app.id
  remove_default_node_pool    = true
  initial_node_count          = 1
  deletion_protection         = true
  networking_mode             = "VPC_NATIVE"
  datapath_provider           = "ADVANCED_DATAPATH"
  enable_shielded_nodes       = true
  enable_intranode_visibility = true
  enable_legacy_abac          = false

  node_config {
    service_account = google_service_account.node.email
    shielded_instance_config {
      enable_secure_boot = true
    }
  }

  release_channel {
    channel = "REGULAR"
  }

  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }

  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = true
  }

  control_plane_endpoints_config {
    dns_endpoint_config {
      allow_external_traffic = true
    }
    ip_endpoints_config {
      enabled = false
    }
  }

  master_auth {
    client_certificate_config {
      issue_client_certificate = false
    }
  }

  workload_identity_config {
    workload_pool = "${var.project}.svc.id.goog"
  }

  binary_authorization {
    evaluation_mode = "PROJECT_SINGLETON_POLICY_ENFORCE"
  }

  security_posture_config {
    mode               = "BASIC"
    vulnerability_mode = "VULNERABILITY_BASIC"
  }

  depends_on = [google_project_iam_member.node, google_compute_router_nat.main]
}

resource "google_container_node_pool" "main" {
  name           = "main"
  cluster        = google_container_cluster.main.id
  node_locations = local.zones

  autoscaling {
    total_min_node_count = var.node_count
    total_max_node_count = var.node_max
    location_policy      = "BALANCED"
  }

  management {
    auto_repair  = true
    auto_upgrade = true
  }

  node_config {
    machine_type    = var.node_type
    image_type      = "COS_CONTAINERD"
    disk_type       = "pd-balanced"
    disk_size_gb    = 50
    service_account = google_service_account.node.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
    metadata        = { disable-legacy-endpoints = "true" }
    shielded_instance_config {
      enable_secure_boot          = true
      enable_integrity_monitoring = true
    }
    workload_metadata_config {
      mode = "GKE_METADATA"
    }
  }
}

# The general deny rules above would also cut traffic inside the cluster.
resource "google_compute_firewall" "cluster" {
  for_each           = toset(["INGRESS", "EGRESS"])
  name               = "${var.name}-cluster-${lower(each.key)}"
  network            = google_compute_network.main.id
  direction          = each.key
  priority           = 1000
  source_ranges      = each.key == "INGRESS" ? [google_compute_subnetwork.app.ip_cidr_range, "100.64.0.0/16"] : null
  destination_ranges = each.key == "EGRESS" ? [google_compute_subnetwork.app.ip_cidr_range, "100.64.0.0/16"] : null
  allow {
    protocol = "tcp"
  }
  allow {
    protocol = "udp"
  }
}

# Lets the pods of service account "app" in namespace "app" use the application identity.
resource "google_service_account_iam_member" "app_pods" {
  service_account_id = google_service_account.app.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${google_container_cluster.main.workload_identity_config[0].workload_pool}[app/app]"
}

output "cluster_name" {
  value = google_container_cluster.main.name
}
