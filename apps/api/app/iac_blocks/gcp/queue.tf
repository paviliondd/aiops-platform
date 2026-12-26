data "google_project" "current" {
  project_id = var.project
}

resource "google_pubsub_topic" "main" {
  for_each = toset(["main", "failed"])
  name     = "${var.name}-${each.key}"
  message_storage_policy {
    allowed_persistence_regions = [var.region]
  }
  depends_on = [google_project_service.main]
}

resource "google_pubsub_subscription" "main" {
  name                 = var.name
  topic                = google_pubsub_topic.main["main"].id
  ack_deadline_seconds = 60
  expiration_policy {
    ttl = ""
  }
  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }
  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.main["failed"].id
    max_delivery_attempts = 5
  }
}

resource "google_pubsub_subscription" "failed" {
  name                       = "${var.name}-failed"
  topic                      = google_pubsub_topic.main["failed"].id
  message_retention_duration = "604800s"
  expiration_policy {
    ttl = ""
  }
}

# Pub/Sub itself moves failed messages, so its service agent needs these two grants.
resource "google_pubsub_topic_iam_member" "dead_letter" {
  topic  = google_pubsub_topic.main["failed"].id
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

resource "google_pubsub_subscription_iam_member" "dead_letter" {
  subscription = google_pubsub_subscription.main.id
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

output "queue_topic" {
  value = google_pubsub_topic.main["main"].id
}
