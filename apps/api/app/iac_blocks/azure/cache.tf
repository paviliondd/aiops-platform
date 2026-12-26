variable "cache_sku" {
  type = string
}

resource "azurerm_managed_redis" "main" {
  name                      = "${var.name}-${random_string.suffix.result}"
  location                  = azurerm_resource_group.main.location
  resource_group_name       = azurerm_resource_group.main.name
  sku_name                  = var.cache_sku
  high_availability_enabled = local.production
  public_network_access     = "Disabled"
  tags                      = local.tags

  default_database {
    client_protocol                    = "Encrypted"
    access_keys_authentication_enabled = false
  }
}

output "cache_endpoint" {
  value = azurerm_managed_redis.main.hostname
}
