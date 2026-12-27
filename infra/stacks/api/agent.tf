# Jimmy, the agent: a service of its own, from the API service's image. It takes questions off a queue, and the API starts
# it when Jimmy's page opens or a question comes in.

module "agent" {
  source      = "../../modules/ecs-service"
  name        = "agent"
  repository  = "api"
  command     = ["uvicorn", "api.agent.main:app", "--host", "0.0.0.0", "--port", "8000"]
  environment = var.environment
  release     = local.ready_release
  platform    = local.platform
  cpu         = 512
  memory      = 1024

  extra_environment = {
    EXCHANGES_BUCKET         = aws_s3_bucket.exchanges.id
    JIMMY_REQUESTS_QUEUE_URL = aws_sqs_queue.jimmy_requests.url
    NOTES_BUCKET             = aws_s3_bucket.notes.id
    PAPERS_BUCKET            = aws_s3_bucket.research_papers.id
    PORTFOLIO_PROFILES_TABLE = aws_dynamodb_table.portfolio_profiles.name
    PROMPTS_TABLE            = aws_dynamodb_table.prompts.name
    SEARCH_ITEMS_QUEUE_URL   = module.search_items.queue_url
    USER_PROFILES_TABLE      = aws_dynamodb_table.user_profiles.name
  }
  extra_policy_json = data.aws_iam_policy_document.agent.json
}

# First in, first out for each chat, so that its questions are answered in order
resource "aws_sqs_queue" "jimmy_requests" {
  name                        = "${local.name}-jimmy-requests.fifo"
  fifo_queue                  = true
  content_based_deduplication = true # each message has its question's ID
  deduplication_scope         = "messageGroup"
  fifo_throughput_limit       = "perMessageGroupId"
  visibility_timeout_seconds  = 120 # the agent keeps extending it while it works
  message_retention_seconds   = 14 * 24 * 60 * 60
}

data "aws_iam_policy_document" "agent" {
  statement {
    actions   = ["sqs:ChangeMessageVisibility", "sqs:DeleteMessage", "sqs:ReceiveMessage"]
    resources = [aws_sqs_queue.jimmy_requests.arn]
  }

  # Finished chats can be searched too
  statement {
    actions   = ["sqs:SendMessage"]
    resources = [module.search_items.queue_arn]
  }

  statement {
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:aws:bedrock:${var.region}::foundation-model/amazon.titan-embed-text-v2:0"]
  }

  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.notes.arn}/*", "${aws_s3_bucket.research_papers.arn}/*"]
  }

  statement {
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.exchanges.arn}/*"]
  }

  statement {
    actions = ["dynamodb:Query"]
    resources = [
      aws_dynamodb_table.portfolio_profiles.arn,
      aws_dynamodb_table.prompts.arn,
      aws_dynamodb_table.user_profiles.arn,
    ]
  }

  # Tells open pages that an answer is ready
  statement {
    actions   = ["execute-api:ManageConnections"]
    resources = ["arn:aws:execute-api:${var.region}:${local.account_id}:*/live/POST/@connections/*"]
  }
}

# For the API
data "aws_iam_policy_document" "ask_agent" {
  statement {
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.jimmy_requests.arn]
  }

  statement {
    actions   = ["ecs:DescribeServices", "ecs:UpdateService"]
    resources = ["arn:aws:ecs:${var.region}:${local.account_id}:service/${local.platform.cluster_name}/${local.name}-agent"]
  }

  # Opening a chat reads its questions and answers
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.exchanges.arn}/*"]
  }
}
