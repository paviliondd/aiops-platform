locals {
  lb_internal = true
  lb_subnets  = [for subnet in aws_subnet.app : subnet.id]
}
