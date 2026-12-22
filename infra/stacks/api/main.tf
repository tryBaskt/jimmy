data "aws_caller_identity" "current" {}

data "terraform_remote_state" "platform" {
  backend = "s3"
  config = {
    bucket = "jimmy-${var.environment}-tfstate-${data.aws_caller_identity.current.account_id}"
    key    = "platform/terraform.tfstate"
    region = var.region
  }
}

module "service" {
  source      = "../../modules/ecs-service"
  name        = "api"
  environment = var.environment
  release     = var.release
  platform    = data.terraform_remote_state.platform.outputs
}
