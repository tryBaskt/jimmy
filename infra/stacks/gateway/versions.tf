terraform {
  required_version = "~> 1.15"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }

  # bucket = jimmy-<environment>-tfstate-<account>, key = gateway/terraform.tfstate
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
      Component   = "gateway"
      ManagedBy   = "terraform"
    }
  }
}
