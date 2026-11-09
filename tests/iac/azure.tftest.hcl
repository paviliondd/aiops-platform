mock_provider "azurerm" {}

variables {
  name = "aiops-private"
  cidr = "10.25.0.0/16"
  location = "southeastasia"
  resource_group = "aiops-sandbox"
}

run "private_network" {
  command = plan

  assert {
    condition     = one(azurerm_virtual_network.private.address_space) == var.cidr
    error_message = "azurerm_virtual_network must match the private network contract."
  }
}
