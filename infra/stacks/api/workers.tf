# Work that takes too long for a request. The API puts it on a queue, and Lambdas do it, even after the API has stopped.

locals {
  image = "${local.platform.repository_urls["api"]}:${local.ready_release}"
  # A queue's address, without waiting for the queue: the email scans Lambda sends to its own
  queue_url = "https://sqs.${var.region}.amazonaws.com/${local.account_id}/${local.name}"
}

# --- Papers compared with watchlist ideas and portfolios ---

module "watchlist_checks" {
  source      = "../../modules/queue-worker"
  name        = "watchlist-checks"
  environment = var.environment
  image       = local.image
  handler     = "api.watchlist_checks.worker.handler"
  platform    = local.platform
  memory      = 1024
  at_once     = 5

  extra_environment = {
    EXCHANGES_BUCKET           = aws_s3_bucket.exchanges.id
    PAPERS_BUCKET              = aws_s3_bucket.research_papers.id
    WATCHLIST_CHECKS_QUEUE_URL = "${local.queue_url}-watchlist-checks"
    PORTFOLIO_PROFILES_TABLE   = aws_dynamodb_table.portfolio_profiles.name
    PROMPTS_TABLE              = aws_dynamodb_table.prompts.name
  }
  extra_policy_json = data.aws_iam_policy_document.watchlist_checks.json
}

data "aws_iam_policy_document" "watchlist_checks" {
  source_policy_documents = [
    data.aws_iam_policy_document.exchanges.json,
    data.aws_iam_policy_document.prompts.json,
    data.aws_iam_policy_document.research_papers.json,
  ]

  statement {
    actions   = ["dynamodb:Query"]
    resources = [aws_dynamodb_table.portfolio_profiles.arn]
  }
}

# --- Portfolio profiles from monthly statements ---

module "portfolio_reports" {
  source      = "../../modules/queue-worker"
  name        = "portfolio-reports"
  environment = var.environment
  image       = local.image
  handler     = "api.portfolios.worker.handler"
  platform    = local.platform
  memory      = 1024
  at_once     = 5

  extra_environment = {
    EXCHANGES_BUCKET            = aws_s3_bucket.exchanges.id
    PORTFOLIO_REPORTS_BUCKET    = aws_s3_bucket.portfolio_reports.id
    PORTFOLIO_REPORTS_QUEUE_URL = "${local.queue_url}-portfolio-reports"
    PORTFOLIO_PROFILES_TABLE    = aws_dynamodb_table.portfolio_profiles.name
    PROMPTS_TABLE               = aws_dynamodb_table.prompts.name
    SEARCH_ITEMS_QUEUE_URL      = module.search_items.queue_url
    WATCHLIST_CHECKS_QUEUE_URL  = module.watchlist_checks.queue_url
  }
  extra_policy_json = data.aws_iam_policy_document.portfolio_reports.json
}

data "aws_iam_policy_document" "portfolio_reports" {
  source_policy_documents = [
    data.aws_iam_policy_document.exchanges.json,
    data.aws_iam_policy_document.portfolios.json,
    data.aws_iam_policy_document.prompts.json,
  ]

  # To itself, for the portfolio's next profile, to check papers against a new one, and to make it searchable
  statement {
    actions = ["sqs:SendMessage"]
    resources = [
      module.search_items.queue_arn,
      module.watchlist_checks.queue_arn,
      "arn:aws:sqs:${var.region}:${local.account_id}:${local.name}-portfolio-reports",
    ]
  }
}

# --- Research papers from email ---

module "email_scans" {
  source      = "../../modules/queue-worker"
  name        = "email-scans"
  environment = var.environment
  image       = local.image
  handler     = "api.email_scans.worker.handler"
  platform    = local.platform
  memory      = 2048 # it reads several emails at once, each up to 25 MB
  at_once     = 5

  extra_environment = {
    EXCHANGES_BUCKET           = aws_s3_bucket.exchanges.id
    PAPERS_BUCKET              = aws_s3_bucket.research_papers.id
    GOOGLE_SECRET_ID           = aws_secretsmanager_secret.google.arn
    EMAIL_SCANS_QUEUE_URL      = "${local.queue_url}-email-scans"
    PROMPTS_TABLE              = aws_dynamodb_table.prompts.name
    SEARCH_ITEMS_QUEUE_URL     = module.search_items.queue_url
    WATCHLIST_CHECKS_QUEUE_URL = module.watchlist_checks.queue_url
  }
  extra_policy_json = data.aws_iam_policy_document.email_scans.json
}

data "aws_iam_policy_document" "email_scans" {
  source_policy_documents = [
    data.aws_iam_policy_document.bedrock.json,
    data.aws_iam_policy_document.exchanges.json,
    data.aws_iam_policy_document.google.json,
    data.aws_iam_policy_document.prompts.json,
    data.aws_iam_policy_document.research_papers.json,
  ]

  statement {
    actions = ["sqs:SendMessage"]
    resources = [
      module.search_items.queue_arn,
      module.watchlist_checks.queue_arn,
      "arn:aws:sqs:${var.region}:${local.account_id}:${local.name}-email-scans",
    ]
  }
}

# --- What Jimmy can search ---

module "search_items" {
  source      = "../../modules/queue-worker"
  name        = "search-items"
  environment = var.environment
  image       = local.image
  handler     = "api.search.worker.handler"
  platform    = local.platform
  memory      = 1024
  at_once     = 2 # Titan limits the tokens in each minute

  extra_environment = {
    EXCHANGES_BUCKET         = aws_s3_bucket.exchanges.id
    NOTES_BUCKET             = aws_s3_bucket.notes.id
    PAPERS_BUCKET            = aws_s3_bucket.research_papers.id
    PORTFOLIO_PROFILES_TABLE = aws_dynamodb_table.portfolio_profiles.name
    SEARCH_ITEMS_QUEUE_URL   = "${local.queue_url}-search-items"
  }
  extra_policy_json = data.aws_iam_policy_document.search_items.json
}

data "aws_iam_policy_document" "search_items" {
  statement {
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:aws:bedrock:${var.region}::foundation-model/amazon.titan-embed-text-v2:0"]
  }

  statement {
    actions = ["s3:GetObject"]
    resources = [
      "${aws_s3_bucket.exchanges.arn}/*", # past chats
      "${aws_s3_bucket.notes.arn}/*",
      "${aws_s3_bucket.research_papers.arn}/*",
    ]
  }

  statement {
    actions   = ["dynamodb:Query"]
    resources = [aws_dynamodb_table.portfolio_profiles.arn]
  }

  # To itself, for an item that changed while it was being split
  statement {
    actions   = ["sqs:SendMessage"]
    resources = ["arn:aws:sqs:${var.region}:${local.account_id}:${local.name}-search-items"]
  }
}

# --- What Jimmy learns about each user, once a day ---

module "user_reviews" {
  source      = "../../modules/queue-worker"
  name        = "user-reviews"
  environment = var.environment
  image       = local.image
  handler     = "api.learning.worker.handler"
  platform    = local.platform
  memory      = 1024
  at_once     = 5

  extra_environment = {
    EXCHANGES_BUCKET            = aws_s3_bucket.exchanges.id
    JIMMY_REQUESTS_QUEUE_URL    = aws_sqs_queue.jimmy_requests.url
    PORTFOLIO_REPORTS_QUEUE_URL = module.portfolio_reports.queue_url
    PROMPTS_TABLE               = aws_dynamodb_table.prompts.name
    SEARCH_ITEMS_QUEUE_URL      = module.search_items.queue_url
    USER_PROFILES_TABLE         = aws_dynamodb_table.user_profiles.name
    USER_REVIEWS_QUEUE_URL      = "${local.queue_url}-user-reviews"
    WATCHLIST_CHECKS_QUEUE_URL  = module.watchlist_checks.queue_url
  }
  extra_policy_json = data.aws_iam_policy_document.user_reviews.json
}

data "aws_iam_policy_document" "user_reviews" {
  source_policy_documents = [
    data.aws_iam_policy_document.exchanges.json,
    data.aws_iam_policy_document.prompts.json,
    data.aws_iam_policy_document.user_profiles.json,
  ]

  # The questions users asked Jimmy
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.exchanges.arn}/*"]
  }

  # To itself, for each user, and to the others, for work that was never put on their queue
  statement {
    actions = ["sqs:SendMessage"]
    resources = [
      aws_sqs_queue.jimmy_requests.arn,
      module.portfolio_reports.queue_arn,
      module.search_items.queue_arn,
      module.watchlist_checks.queue_arn,
      "arn:aws:sqs:${var.region}:${local.account_id}:${local.name}-user-reviews",
    ]
  }
}

resource "aws_scheduler_schedule_group" "user_reviews" {
  name = "${local.name}-user-reviews"
}

resource "aws_scheduler_schedule" "user_reviews" {
  name                = "daily"
  description         = "Has Jimmy review what's new about each user"
  group_name          = aws_scheduler_schedule_group.user_reviews.name
  schedule_expression = "cron(0 8 * * ? *)" # night in the US

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = module.user_reviews.queue_arn
    role_arn = aws_iam_role.user_review_schedule.arn
    input    = jsonencode({ daily = true })
  }

  depends_on = [aws_iam_role_policy.user_review_schedule]
}

resource "aws_iam_role" "user_review_schedule" {
  name                 = "${local.name}-user-review-schedule"
  assume_role_policy   = data.aws_iam_policy_document.scheduler.json
  permissions_boundary = "arn:aws:iam::${local.account_id}:policy/${local.name}-boundary"
}

data "aws_iam_policy_document" "user_review_schedule" {
  statement {
    actions   = ["sqs:SendMessage"]
    resources = [module.user_reviews.queue_arn]
  }
}

resource "aws_iam_role_policy" "user_review_schedule" {
  name   = "send"
  role   = aws_iam_role.user_review_schedule.id
  policy = data.aws_iam_policy_document.user_review_schedule.json
}

# --- Scheduled email scans ---

# The API adds a schedule here for each email account, as often as its user chose
resource "aws_scheduler_schedule_group" "email_scans" {
  name = "${local.name}-email-scans"
}

resource "aws_scheduler_schedule" "retry_links" {
  name                = "retry-links"
  description         = "Tries links in emails again if their site was down"
  group_name          = aws_scheduler_schedule_group.email_scans.name
  schedule_expression = "rate(1 day)"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = module.email_scans.queue_arn
    role_arn = aws_iam_role.email_scan_schedules.arn
    input    = jsonencode({ retry_links = true })
  }

  depends_on = [aws_iam_role_policy.email_scan_schedules]
}

data "aws_iam_policy_document" "scheduler" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "email_scan_schedules" {
  name                 = "${local.name}-email-scan-schedules"
  assume_role_policy   = data.aws_iam_policy_document.scheduler.json
  permissions_boundary = "arn:aws:iam::${local.account_id}:policy/${local.name}-boundary"
}

data "aws_iam_policy_document" "email_scan_schedules" {
  statement {
    actions   = ["sqs:SendMessage"]
    resources = [module.email_scans.queue_arn]
  }
}

resource "aws_iam_role_policy" "email_scan_schedules" {
  name   = "send"
  role   = aws_iam_role.email_scan_schedules.id
  policy = data.aws_iam_policy_document.email_scan_schedules.json
}

# --- Google sign-in ---

# The deploy workflow fills this from the GitHub environment's GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET
resource "aws_secretsmanager_secret" "google" {
  name        = "${local.name}-google-sign-in"
  description = "Jimmy's Google client, which users connect Gmail through (client_id and client_secret)"
}

data "aws_iam_policy_document" "google" {
  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.google.arn]
  }
}

# --- What the API needs to hand work over ---

data "aws_iam_policy_document" "hand_over" {
  statement {
    actions = ["sqs:SendMessage"]
    resources = [
      module.watchlist_checks.queue_arn,
      module.portfolio_reports.queue_arn,
      module.email_scans.queue_arn,
      module.search_items.queue_arn,
    ]
  }

  statement {
    actions   = ["scheduler:CreateSchedule", "scheduler:DeleteSchedule", "scheduler:GetSchedule", "scheduler:UpdateSchedule"]
    resources = ["arn:aws:scheduler:${var.region}:${local.account_id}:schedule/${aws_scheduler_schedule_group.email_scans.name}/*"]
  }

  statement {
    actions   = ["iam:PassRole"]
    resources = [aws_iam_role.email_scan_schedules.arn]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["scheduler.amazonaws.com"]
    }
  }
}
