data "aws_caller_identity" "current" {}

data "terraform_remote_state" "stack" {
  for_each = toset(["platform", "frontend"])
  backend  = "s3"
  config = {
    bucket = "jimmy-${var.environment}-tfstate-${data.aws_caller_identity.current.account_id}"
    key    = "${each.key}/terraform.tfstate"
    region = var.region
  }
}

module "service" {
  source      = "../../modules/ecs-service"
  name        = "api"
  environment = var.environment
  release     = var.release
  platform    = data.terraform_remote_state.stack["platform"].outputs

  extra_environment = { PAPERS_BUCKET = aws_s3_bucket.research_papers.id }
  extra_policy_json = data.aws_iam_policy_document.extra.json
}

data "aws_iam_policy_document" "extra" {
  source_policy_documents = [
    data.aws_iam_policy_document.kimi.json,
    data.aws_iam_policy_document.research_papers.json,
  ]
}

# Checks watchlist ideas and research papers. The profile sends each call to whichever US region has room.
data "aws_iam_policy_document" "kimi" {
  statement {
    actions = ["bedrock:InvokeModel"]
    resources = [
      "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/us.moonshotai.kimi-k3",
      "arn:aws:bedrock:*::foundation-model/moonshotai.kimi-k3",
    ]
  }
}
