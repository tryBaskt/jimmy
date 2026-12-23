# Updates the tables, and adds the first version of new prompts, on each deploy, before anything runs the new version.
# The Lambda runs a function from the API service's image, and uses the database through the Data API.

locals {
  # The new version, once its tables are ready. Whatever uses this waits for them, and stays on the old version if
  # updating them fails.
  ready_release = aws_lambda_invocation.migrations.triggers.release
}

resource "aws_lambda_invocation" "migrations" {
  function_name = aws_lambda_function.migrations.function_name
  input         = "{}"
  triggers      = { release = var.release }
}

resource "aws_lambda_function" "migrations" {
  function_name = "${local.name}-migrations"
  package_type  = "Image"
  image_uri     = "${local.platform.repository_urls["api"]}:${var.release}"
  architectures = ["arm64"]
  memory_size   = 512
  timeout       = 300
  role          = aws_iam_role.migrations.arn

  image_config {
    entry_point = ["python", "-m", "awslambdaric"]
    command     = ["api.migrate.handler"]
  }

  environment {
    variables = {
      DB_CLUSTER_ARN = local.platform.database_cluster_arn
      DB_SECRET_ARN  = local.platform.database_secret_arn
      PGDATABASE     = local.platform.database_name
      PROMPTS_TABLE  = aws_dynamodb_table.prompts.name
    }
  }

  depends_on = [aws_cloudwatch_log_group.migrations, aws_iam_role_policy.migrations]
}

resource "aws_cloudwatch_log_group" "migrations" {
  name              = "/aws/lambda/${local.name}-migrations"
  retention_in_days = 30
}

data "aws_iam_policy_document" "lambda" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "migrations" {
  name                 = "${local.name}-migrations"
  assume_role_policy   = data.aws_iam_policy_document.lambda.json
  permissions_boundary = "arn:aws:iam::${local.account_id}:policy/${local.name}-boundary"
}

data "aws_iam_policy_document" "migrations" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.migrations.arn}:*"]
  }

  statement {
    actions   = ["rds-data:BeginTransaction", "rds-data:CommitTransaction", "rds-data:ExecuteStatement", "rds-data:RollbackTransaction"]
    resources = [local.platform.database_cluster_arn]
  }

  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [local.platform.database_secret_arn]
  }

  statement {
    actions   = ["dynamodb:PutItem"]
    resources = [aws_dynamodb_table.prompts.arn]
  }
}

resource "aws_iam_role_policy" "migrations" {
  name   = "migrations"
  role   = aws_iam_role.migrations.id
  policy = data.aws_iam_policy_document.migrations.json
}
