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

  assert {
    condition     = length(aws_default_security_group.private.ingress) == 0 && length(aws_default_security_group.private.egress) == 0
    error_message = "aws_default_security_group must restrict all traffic."
  }

  assert {
    condition     = aws_flow_log.private.traffic_type == "ALL" && aws_flow_log.private.log_destination_type == "s3"
    error_message = "aws_flow_log must capture all VPC traffic to S3."
  }
}
