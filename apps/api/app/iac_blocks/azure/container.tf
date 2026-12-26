variable "app_port" {
  type = number
}

variable "app_count" {
  description = "Containers that always run."
  type        = number
}

variable "app_max" {
  type = number
}

variable "task_cpu" {
  type = number
}

variable "task_memory" {
  type = string
}

variable "image_tag" {
  description = "Tag to run. Push the image to the registry in the outputs first."
  type        = string
  validation {
    condition     = var.image_tag != "latest"
    error_message = "Use a version tag or commit id, not latest."
  }
}

resource "azurerm_container_registry" "main" {
  name                   = local.global_name
  location               = azurerm_resource_group.main.location
  resource_group_name    = azurerm_resource_group.main.name
  sku                    = "Standard"
  admin_enabled          = false
  anonymous_pull_enabled = false
  tags                   = local.tags
}

resource "azurerm_role_assignment" "pull" {
  scope                = azurerm_container_registry.main.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_container_app_environment" "main" {
  name                           = var.name
  location                       = azurerm_resource_group.main.location
  resource_group_name            = azurerm_resource_group.main.name
  infrastructure_subnet_id       = azurerm_subnet.app.id
  internal_load_balancer_enabled = !local.public_app
  zone_redundancy_enabled        = var.zones > 1
  logs_destination               = "azure-monitor"
  tags                           = local.tags

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }

  lifecycle {
    ignore_changes = [infrastructure_resource_group_name]
  }
}

resource "azurerm_monitor_diagnostic_setting" "container" {
  name                       = "logs"
  target_resource_id         = azurerm_container_app_environment.main.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  enabled_log {
    category_group = "allLogs"
  }
}

resource "azurerm_container_app" "app" {
  name                         = var.name
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app.id]
  }

  registry {
    server   = azurerm_container_registry.main.login_server
    identity = azurerm_user_assigned_identity.app.id
  }

  # Azure terminates HTTPS with a certificate it manages. Plain HTTP is redirected.
  ingress {
    external_enabled           = local.app_reachable
    target_port                = var.app_port
    transport                  = "auto"
    allow_insecure_connections = false
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = var.app_count
    max_replicas = var.app_max
    container {
      name   = "app"
      image  = "${azurerm_container_registry.main.login_server}/app:${var.image_tag}"
      cpu    = var.task_cpu
      memory = var.task_memory
      env {
        name  = "PORT"
        value = tostring(var.app_port)
      }
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.app.client_id
      }
      liveness_probe {
        transport = "HTTP"
        path      = "/health"
        port      = var.app_port
      }
    }
    http_scale_rule {
      name                = "requests"
      concurrent_requests = "50"
    }
  }

  depends_on = [azurerm_role_assignment.pull]
}

output "image_repository" {
  value = "${azurerm_container_registry.main.login_server}/app"
}

output "url" {
  value = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}
