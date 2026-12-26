resource "google_storage_bucket" "data" {
  name                        = "${var.name}-data-${random_string.suffix.result}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning {
    enabled = true
  }
  logging {
    log_bucket        = google_storage_bucket.logs.name
    log_object_prefix = "data"
  }
  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      days_since_noncurrent_time = 90
    }
  }
}

resource "google_storage_bucket" "logs" {
  name                        = "${var.name}-logs-${random_string.suffix.result}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning {
    enabled = true
  }
  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      age = local.production ? 365 : 30
    }
  }
}

resource "google_storage_bucket_iam_member" "log_delivery" {
  bucket = google_storage_bucket.logs.name
  role   = "roles/storage.objectCreator"
  member = "group:cloud-storage-analytics@google.com"
}

output "bucket" {
  value = google_storage_bucket.data.url
}
