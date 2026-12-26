# The application signs in with its own identity, so there is no database password.
resource "google_sql_user" "app" {
  name     = var.db_engine == "postgres" ? trimsuffix(google_service_account.app.email, ".gserviceaccount.com") : google_service_account.app.email
  instance = google_sql_database_instance.main.name
  type     = "CLOUD_IAM_SERVICE_ACCOUNT"
}

resource "google_project_iam_member" "app_database" {
  for_each = toset(["roles/cloudsql.client", "roles/cloudsql.instanceUser"])
  project  = var.project
  role     = each.key
  member   = google_service_account.app.member
  condition {
    title      = "own-instance"
    expression = "resource.name == 'projects/${var.project}/instances/${google_sql_database_instance.main.name}' && resource.service == 'sqladmin.googleapis.com'"
  }
}
