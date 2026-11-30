variable "environment" {
  description = "Deployment environment name, e.g. dev2. Matches the GitHub environment and branch."
  type        = string
}

variable "region" {
  description = "AWS region for this stack."
  type        = string
  default     = "us-east-1"
}

variable "vpc_cidr" {
  description = "CIDR block for this environment's VPC (dev uses 10.42.0.0/24)."
  type        = string
  default     = "10.43.0.0/16"
}

variable "engine_version" {
  description = "Aurora PostgreSQL version (16.3+ supports scaling to zero)."
  type        = string
  default     = "16.15"
}

variable "max_capacity" {
  description = "Maximum Aurora Serverless v2 capacity in ACUs."
  type        = number
  default     = 2
}
