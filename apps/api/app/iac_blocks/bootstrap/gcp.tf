# Run once by a project owner: state storage and the two identities the pipeline uses.
# There is no service account key: GitHub proves its identity with a short-lived token.
terraform {
  required_version = ">= 1.11.0, < 2.0.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.50"
    }
  }
}

provider "google" {
  project = var.project
  region  = var.region
}

variable "project" {
  type = string
}

variable "name" {
  type = string
}

variable "region" {
  type = string
}

variable "github_repository" {
  description = "Repository allowed to deploy, as owner/name."
  type        = string
  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repository))
    error_message = "Use owner/name."
  }
}

locals {
  # Only the roles this design needs.
  apply_roles = __ROLES__
  # The only roles the pipeline may hand to the application.
  grantable = __GRANTABLE__
}

data "google_project" "current" {}

resource "google_project_service" "main" {
  for_each           = toset(["iam", "iamcredentials", "sts", "cloudresourcemanager", "serviceusage", "storage"])
  service            = "${each.value}.googleapis.com"
  disable_on_destroy = false
}

resource "google_storage_bucket" "state" {
  name                        = "${var.project}-${var.name}-tfstate"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning {
    enabled = true
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "${var.name}-github"
  depends_on                = [google_project_service.main]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  attribute_mapping                  = { "google.subject" = "assertion.sub", "attribute.repository" = "assertion.repository" }
  attribute_condition                = "assertion.repository == '${var.github_repository}'"
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account" "pipeline" {
  for_each   = toset(["plan", "apply"])
  account_id = "${substr(var.name, 0, 22)}-${each.key}"
  depends_on = [google_project_service.main]
}

resource "google_service_account_iam_member" "github" {
  for_each           = { plan = "pull_request", main = "ref:refs/heads/main", apply = "environment:production" }
  service_account_id = google_service_account.pipeline[each.key == "apply" ? "apply" : "plan"].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/subject/repo:${var.github_repository}:${each.value}"
}

resource "google_storage_bucket_iam_member" "state" {
  for_each = google_service_account.pipeline
  bucket   = google_storage_bucket.state.name
  role     = "roles/storage.objectAdmin"
  member   = each.value.member
}

resource "google_project_iam_member" "plan" {
  for_each = toset(["roles/viewer", "roles/iam.securityReviewer"])
  project  = var.project
  role     = each.key
  member   = google_service_account.pipeline["plan"].member
}

resource "google_project_iam_member" "apply" {
  for_each = toset(local.apply_roles)
  project  = var.project
  role     = each.key
  member   = google_service_account.pipeline["apply"].member
}

resource "google_project_iam_member" "grant" {
  project = var.project
  role    = "roles/resourcemanager.projectIamAdmin"
  member  = google_service_account.pipeline["apply"].member
  condition {
    title      = "only-application-roles"
    expression = "api.getAttribute('iam.googleapis.com/modifiedGrantsByRole', []).hasOnly([${join(", ", [for r in local.grantable : "'${r}'"])}])"
  }
}

output "github_variables" {
  description = "Save these as repository variables (not secrets)."
  value = {
    GCP_PROVIDER      = google_iam_workload_identity_pool_provider.github.name
    GCP_PLAN_ACCOUNT  = google_service_account.pipeline["plan"].email
    GCP_APPLY_ACCOUNT = google_service_account.pipeline["apply"].email
    STATE_BUCKET      = google_storage_bucket.state.name
  }
}
