# Identity of the application. It starts with no permission; each service grants only its own.
resource "azurerm_user_assigned_identity" "app" {
  name                = "${var.name}-app"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

output "application_identity_client_id" {
  value = azurerm_user_assigned_identity.app.client_id
}
