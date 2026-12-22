variable "environment" {
  description = "dev2 or prod"
  type        = string
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "user_pool_id" {
  type = string
}

variable "user_pool_client_id" {
  type = string
}
