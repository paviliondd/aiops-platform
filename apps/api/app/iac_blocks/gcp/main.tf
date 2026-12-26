terraform {
  required_version = ">= 1.11.0, < 2.0.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.50"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}

provider "google" {
  project = var.project
  region  = var.region
  default_labels = {
    project     = var.name
    environment = var.environment
  }
}

variable "project" {
  description = "Google Cloud project ID."
  type        = string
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
  description = "dev, staging or production. Production keeps deletion protection on."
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
  description = "Number of zones to spread across."
  type        = number
}

data "google_compute_zones" "available" {
  region     = var.region
  status     = "UP"
  depends_on = [google_project_service.main]
}

locals {
  production = var.environment == "production"
  zones      = slice(data.google_compute_zones.available.names, 0, var.zones)
}

resource "google_project_service" "main" {
  for_each           = local.apis
  service            = "${each.value}.googleapis.com"
  disable_on_destroy = false
}

resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}
