mock_provider "aws" {}

variables {
  name = "aiops-private"
  cidr = "10.24.0.0/16"
  region = "ap-southeast-1"
}

run "private_network" {
  command = plan

  assert {
    condition     = aws_vpc.private.cidr_block == var.cidr
    error_message = "aws_vpc must match the private network contract."
  }
}
