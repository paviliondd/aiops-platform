output "network_id" {
  value = google_compute_network.private.id
}

output "app_instance_id" {
  value = google_compute_instance.app.id
}

output "db_instance_name" {
  value = google_sql_database_instance.db.name
}
