variable "environment" {
  description = "dev2 or prod"
  type        = string
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "release" {
  description = "Image tag to run: the git commit GitHub Actions built"
  type        = string
}
