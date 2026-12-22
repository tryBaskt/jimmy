terraform {
  required_version = "~> 1.15"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # bucket = jimmy-<environment>-tfstate-<account>, key = platform/terraform.tfstate
  backend "s3" {
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Application = "jimmy"
      Environment = var.environment
      Component   = "platform"
      ManagedBy   = "terraform"
    }
  }
}
