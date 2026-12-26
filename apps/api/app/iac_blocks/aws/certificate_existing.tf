variable "certificate_arn" {
  description = "ACM certificate for the load balancer, in the same region. Traffic is never served over plain HTTP."
  type        = string
  validation {
    condition     = can(regex("^arn:aws[a-z-]*:acm:[a-z0-9-]+:[0-9]{12}:certificate/[0-9a-f-]{36}$", var.certificate_arn))
    error_message = "Enter the ARN of an issued ACM certificate."
  }
}

locals {
  certificate_arn = var.certificate_arn
}
