variable "app_port" {
  description = "Port the application listens on."
  type        = number
  validation {
    condition     = var.app_port >= 1024 && var.app_port <= 65535
    error_message = "Use an unprivileged port, 1024 to 65535, so the application does not need root."
  }
}

resource "aws_security_group" "app" {
  name        = "${var.name}-app"
  description = "Application. Every allowed flow is a separate rule."
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "${var.name}-app" }
}

output "application_security_group_id" {
  description = "Attach this group to anything that must reach the services of this stack."
  value       = aws_security_group.app.id
}

locals {
  app_sg = aws_security_group.app.id
}
