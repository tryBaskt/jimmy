# A queue, and the Lambda that works through it, one message at a time. The Lambda runs a function from the API service's
# image.
#
# It's outside the private network, so it can reach the internet for free, and uses the database through the Data API.

terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  full_name       = "jimmy-${var.environment}-${var.name}"
  account_id      = data.aws_caller_identity.current.account_id
  timeout_seconds = 900 # the most Lambda allows
}

resource "aws_sqs_queue" "main" {
  name                       = local.full_name
  visibility_timeout_seconds = local.timeout_seconds + 60 # a message comes back if the Lambda is cut off
  message_retention_seconds  = 14 * 24 * 60 * 60
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/aws/lambda/${local.full_name}"
  retention_in_days = 30
}

resource "aws_lambda_function" "worker" {
  function_name = local.full_name
  package_type  = "Image"
  image_uri     = var.image
  architectures = ["arm64"]
  memory_size   = var.memory
  timeout       = local.timeout_seconds
  role          = aws_iam_role.worker.arn

  image_config {
    entry_point = ["python", "-m", "awslambdaric"]
    command     = [var.handler]
  }

  environment {
    variables = merge({
      KMS_KEY_ID     = var.platform.plugin_keys_kms_arn
      DB_CLUSTER_ARN = var.platform.database_cluster_arn
      DB_SECRET_ARN  = var.platform.database_secret_arn
      PGDATABASE     = var.platform.database_name
    }, var.extra_environment)
  }

  depends_on = [aws_cloudwatch_log_group.worker, aws_iam_role_policy.worker]
}

resource "aws_lambda_event_source_mapping" "queue" {
  event_source_arn        = aws_sqs_queue.main.arn
  function_name           = aws_lambda_function.worker.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.at_once
  }
}

# --- Permissions ---

data "aws_iam_policy_document" "lambda" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "worker" {
  name                 = local.full_name
  assume_role_policy   = data.aws_iam_policy_document.lambda.json
  permissions_boundary = "arn:aws:iam::${local.account_id}:policy/jimmy-${var.environment}-boundary"
}

data "aws_iam_policy_document" "worker" {
  source_policy_documents = [var.extra_policy_json]

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.worker.arn}:*"]
  }

  statement {
    actions   = ["sqs:ChangeMessageVisibility", "sqs:DeleteMessage", "sqs:GetQueueAttributes", "sqs:ReceiveMessage"]
    resources = [aws_sqs_queue.main.arn]
  }

  statement {
    actions   = ["rds-data:BeginTransaction", "rds-data:CommitTransaction", "rds-data:ExecuteStatement", "rds-data:RollbackTransaction"]
    resources = [var.platform.database_cluster_arn]
  }

  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.platform.database_secret_arn]
  }

  statement {
    actions   = ["kms:Decrypt"]
    resources = [var.platform.plugin_keys_kms_arn]
  }
}

resource "aws_iam_role_policy" "worker" {
  name   = "worker"
  role   = aws_iam_role.worker.id
  policy = data.aws_iam_policy_document.worker.json
}
