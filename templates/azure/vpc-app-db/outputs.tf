output "vnet_id" {
  value = azurerm_virtual_network.private.id
}

output "app_vm_id" {
  value = azurerm_linux_virtual_machine.app.id
}

output "db_server_id" {
  value = azurerm_postgresql_flexible_server.db.id
}
