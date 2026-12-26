terraform {
  required_version = ">= 1.11.0, < 2.0.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.55"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}

# The subscription comes from ARM_SUBSCRIPTION_ID, so it is never written into these files.
provider "azurerm" {
  storage_use_azuread = true
  features {
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
  }
}

variable "name" {
  description = "Prefix for every resource name."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,22}[a-z0-9]$", var.name))
    error_message = "Use 3 to 24 lowercase letters, digits or dashes."
  }
}

variable "environment" {
  description = "dev, staging or production"
  type        = string
  validation {
    condition     = contains(["dev", "staging", "production"], var.environment)
    error_message = "Use dev, staging or production."
  }
}

variable "region" {
  type = string
}

variable "zones" {
  description = "Number of availability zones to spread across."
  type        = number
}

data "azurerm_client_config" "current" {}

locals {
  production = var.environment == "production"
  zones      = slice(["1", "2", "3"], 0, var.zones)
  tags       = { Project = var.name, Environment = var.environment, ManagedBy = "terraform" }
  # Storage, registry and database names are global, letters and digits only.
  global_name = "${substr(replace(var.name, "-", ""), 0, 14)}${random_string.suffix.result}"
}

resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

resource "azurerm_resource_group" "main" {
  name     = var.name
  location = var.region
  tags     = local.tags
}

resource "azurerm_log_analytics_workspace" "main" {
  name                         = "${var.name}-logs"
  location                     = azurerm_resource_group.main.location
  resource_group_name          = azurerm_resource_group.main.name
  retention_in_days            = local.production ? 365 : 30
  local_authentication_enabled = false
  tags                         = local.tags
}
