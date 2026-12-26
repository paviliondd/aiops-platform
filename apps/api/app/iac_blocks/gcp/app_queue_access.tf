resource "google_pubsub_topic_iam_member" "app" {
  topic  = google_pubsub_topic.main["main"].id
  role   = "roles/pubsub.publisher"
  member = google_service_account.app.member
}

resource "google_pubsub_subscription_iam_member" "app" {
  subscription = google_pubsub_subscription.main.id
  role         = "roles/pubsub.subscriber"
  member       = google_service_account.app.member
}
