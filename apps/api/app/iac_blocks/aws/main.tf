terraform {
  required_version = ">= 1.11.0, < 2.0.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.100"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = var.name
      Environment = var.environment
      ManagedBy   = "terraform"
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

variable "permissions_boundary" {
  description = "Upper limit for every role of this stack. The pipeline sets it to the policy that bootstrap creates."
  type        = string
  default     = null
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  production = var.environment == "production"
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
}
