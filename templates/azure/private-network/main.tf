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
