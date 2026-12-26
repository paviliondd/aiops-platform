# Run once by a subscription owner: state storage and the two identities the pipeline uses.
# There is no client secret: GitHub proves its identity with a short-lived token.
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

provider "azurerm" {
  storage_use_azuread = true
  features {}
}

variable "name" {
  type = string
}

variable "region" {
  type = string
}

variable "github_repository" {
  description = "Repository allowed to deploy, as owner/name."
  type        = string
  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repository))
    error_message = "Use owner/name."
  }
}

data "azurerm_client_config" "current" {}
data "azurerm_subscription" "current" {}

locals {
  subjects = { plan = "pull_request", main = "ref:refs/heads/main", apply = "environment:production" }
  # The only roles the pipeline may hand to the application.
  assignable = {
    pull       = "7f951dda-4ed3-4680-a7ca-43fe172d538d"
    network    = "4d97b98b-1d4f-4787-a291-c67834d212e7"
    blob       = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"
    bus_send   = "69a216fc-b8fb-44d8-bc22-1f3c2cd27a39"
    bus_read   = "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0"
    vault_read = "4633458b-17de-408a-b874-0445c86b69e6"
  }
}

resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

resource "azurerm_resource_group" "state" {
  name     = "${var.name}-pipeline"
  location = var.region
}

resource "azurerm_storage_account" "state" {
  name                            = "${substr(replace(var.name, "-", ""), 0, 12)}tf${random_string.suffix.result}"
  location                        = azurerm_resource_group.state.location
  resource_group_name             = azurerm_resource_group.state.name
  account_tier                    = "Standard"
  account_replication_type        = "ZRS"
  min_tls_version                 = "TLS1_2"
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  blob_properties {
    versioning_enabled = true
    delete_retention_policy {
      days = 30
    }
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_storage_container" "state" {
  name               = "tfstate"
  storage_account_id = azurerm_storage_account.state.id
}

resource "azurerm_user_assigned_identity" "pipeline" {
  for_each            = toset(["plan", "apply"])
  name                = "${var.name}-${each.key}"
  location            = azurerm_resource_group.state.location
  resource_group_name = azurerm_resource_group.state.name
}

resource "azurerm_federated_identity_credential" "github" {
  for_each            = local.subjects
  name                = "github-${each.key}"
  resource_group_name = azurerm_resource_group.state.name
  parent_id           = azurerm_user_assigned_identity.pipeline[each.key == "apply" ? "apply" : "plan"].id
  issuer              = "https://token.actions.githubusercontent.com"
  subject             = "repo:${var.github_repository}:${each.value}"
  audience            = ["api://AzureADTokenExchange"]
}

resource "azurerm_role_assignment" "state" {
  for_each             = azurerm_user_assigned_identity.pipeline
  scope                = azurerm_storage_container.state.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = each.value.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "access" {
  for_each             = { plan = "Reader", apply = "Contributor" }
  scope                = data.azurerm_subscription.current.id
  role_definition_name = each.value
  principal_id         = azurerm_user_assigned_identity.pipeline[each.key].principal_id
  principal_type       = "ServicePrincipal"
}

# Contributor cannot grant access. This adds only the roles listed above, and only for applications.
resource "azurerm_role_assignment" "grant" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Role Based Access Control Administrator"
  principal_id         = azurerm_user_assigned_identity.pipeline["apply"].principal_id
  principal_type       = "ServicePrincipal"
  condition_version    = "2.0"
  condition            = <<-EOT
    (
      (!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'}))
      OR
      (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${join(", ", values(local.assignable))}}
       AND @Request[Microsoft.Authorization/roleAssignments:PrincipalType] StringEqualsIgnoreCase 'ServicePrincipal')
    )
    AND
    (
      (!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'}))
      OR
      (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${join(", ", values(local.assignable))}})
    )
  EOT
}

output "github_variables" {
  description = "Save these as repository variables (not secrets)."
  value = {
    AZURE_TENANT_ID       = data.azurerm_client_config.current.tenant_id
    AZURE_SUBSCRIPTION_ID = data.azurerm_client_config.current.subscription_id
    AZURE_PLAN_CLIENT_ID  = azurerm_user_assigned_identity.pipeline["plan"].client_id
    AZURE_APPLY_CLIENT_ID = azurerm_user_assigned_identity.pipeline["apply"].client_id
    STATE_ACCOUNT         = azurerm_storage_account.state.name
  }
}
