output "vpc_id" {
  value = aws_vpc.private.id
}

output "app_instance_id" {
  value = aws_instance.app.id
}

output "db_instance_id" {
  value = aws_db_instance.db.id
}
