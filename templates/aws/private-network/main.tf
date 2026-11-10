terraform {
  required_version = "~> 1.11.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "= 5.100.0"
    }
  }
}

provider "aws" {
  region = var.region
}

resource "aws_vpc" "private" {
  cidr_block           = var.cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = var.name }
}

resource "aws_default_security_group" "private" {
  vpc_id = aws_vpc.private.id
  tags   = { Name = "${var.name}-default-sg" }
}

resource "aws_flow_log" "private" {
  vpc_id               = aws_vpc.private.id
  traffic_type         = "ALL"
  log_destination_type = "s3"
  log_destination      = "arn:aws:s3:::${var.name}-flow-logs"
  tags                 = { Name = "${var.name}-flow-log" }
}
