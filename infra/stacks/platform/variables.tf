variable "environment" {
  description = "dev2 or prod"
  type        = string
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "vpc_cidr" {
  type = string
}

variable "database_max_acu" {
  description = "Most Aurora can scale up to. 1 ACU is about 2 GB of memory."
  type        = number
}
