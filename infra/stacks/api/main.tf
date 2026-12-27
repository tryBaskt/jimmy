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

locals {
  name       = "jimmy-${var.environment}"
  account_id = data.aws_caller_identity.current.account_id
  platform   = data.terraform_remote_state.stack["platform"].outputs
}

module "service" {
  source      = "../../modules/ecs-service"
  name        = "api"
  environment = var.environment
  release     = local.ready_release
  platform    = local.platform

  extra_environment = {
    AGENT_SERVICE               = "${local.name}-agent"
    JIMMY_REQUESTS_QUEUE_URL    = aws_sqs_queue.jimmy_requests.url
    EXCHANGES_BUCKET            = aws_s3_bucket.exchanges.id
    NOTES_BUCKET                = aws_s3_bucket.notes.id
    PAPERS_BUCKET               = aws_s3_bucket.research_papers.id
    WEB_URL                     = data.terraform_remote_state.stack["frontend"].outputs.url
    GOOGLE_SECRET_ID            = aws_secretsmanager_secret.google.arn
    WATCHLIST_CHECKS_QUEUE_URL  = module.watchlist_checks.queue_url
    PORTFOLIO_REPORTS_BUCKET    = aws_s3_bucket.portfolio_reports.id
    PORTFOLIO_REPORTS_QUEUE_URL = module.portfolio_reports.queue_url
    PORTFOLIO_PROFILES_TABLE    = aws_dynamodb_table.portfolio_profiles.name
    EMAIL_SCANS_QUEUE_URL       = module.email_scans.queue_url
    EMAIL_SCANS_QUEUE_ARN       = module.email_scans.queue_arn
    SCAN_SCHEDULE_GROUP         = aws_scheduler_schedule_group.email_scans.name
    SCAN_SCHEDULE_ROLE_ARN      = aws_iam_role.email_scan_schedules.arn
    PROMPTS_TABLE               = aws_dynamodb_table.prompts.name
    SEARCH_ITEMS_QUEUE_URL      = module.search_items.queue_url
    USER_PROFILES_TABLE         = aws_dynamodb_table.user_profiles.name
  }
  extra_policy_json = data.aws_iam_policy_document.extra.json
}

data "aws_iam_policy_document" "extra" {
  source_policy_documents = [
    data.aws_iam_policy_document.ask_agent.json,
    data.aws_iam_policy_document.bedrock.json,
    data.aws_iam_policy_document.exchanges.json,
    data.aws_iam_policy_document.google.json,
    data.aws_iam_policy_document.hand_over.json,
    data.aws_iam_policy_document.notes.json,
    data.aws_iam_policy_document.portfolios.json,
    data.aws_iam_policy_document.prompts.json,
    data.aws_iam_policy_document.research_papers.json,
    data.aws_iam_policy_document.user_profiles.json,
  ]
}

# Kimi K3 checks watchlist ideas and research papers. Its profile sends each call to whichever US region has room.
# Titan makes the vectors that find papers that look alike.
data "aws_iam_policy_document" "bedrock" {
  statement {
    actions = ["bedrock:InvokeModel"]
    resources = [
      "arn:aws:bedrock:${var.region}:${local.account_id}:inference-profile/us.moonshotai.kimi-k3",
      "arn:aws:bedrock:*::foundation-model/moonshotai.kimi-k3",
      "arn:aws:bedrock:${var.region}::foundation-model/amazon.titan-embed-text-v2:0",
    ]
  }
}
