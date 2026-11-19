terraform {
  required_version = "~> 1.11.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "= 4.31.0"
    }
  }
}

provider "azurerm" {
  features {}
  resource_provider_registrations = "none"
}

resource "azurerm_virtual_network" "private" {
  name                = var.name
  address_space       = [var.cidr]
  location            = var.location
  resource_group_name = var.resource_group
}

resource "azurerm_linux_virtual_machine" "app" {
  name                            = "${var.name}-app"
  resource_group_name             = var.resource_group
  location                        = var.location
  size                            = "Standard_B2s"
  admin_username                  = "aiopsadmin"
  disable_password_authentication = true
  network_interface_ids           = []

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
  }
}

resource "azurerm_postgresql_flexible_server" "db" {
  name                          = "${var.name}-db"
  resource_group_name           = var.resource_group
  location                      = var.location
  version                       = "16"
  sku_name                      = "GP_Standard_D2s_v3"
  storage_mb                    = 32768
  public_network_access_enabled = false
  geo_redundant_backup_enabled  = true
}
