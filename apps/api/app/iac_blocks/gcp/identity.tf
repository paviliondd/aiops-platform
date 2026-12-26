# Identity of the application. It can write logs and metrics; each service grants only its own access.
resource "google_service_account" "app" {
  account_id   = "${var.name}-app"
  display_name = "${var.name} application"
  depends_on   = [google_project_service.main]
}

resource "google_project_iam_member" "app" {
  for_each = toset(["roles/logging.logWriter", "roles/monitoring.metricWriter"])
  project  = var.project
  role     = each.key
  member   = google_service_account.app.member
}
