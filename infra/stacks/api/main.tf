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

  extra_policy_json = data.aws_iam_policy_document.kimi.json
}

# Checks and names watchlist ideas. The profile sends each call to whichever US region has room.
data "aws_iam_policy_document" "kimi" {
  statement {
    actions = ["bedrock:InvokeModel"]
    resources = [
      "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/us.moonshotai.kimi-k3",
      "arn:aws:bedrock:*::foundation-model/moonshotai.kimi-k3",
    ]
  }
}
