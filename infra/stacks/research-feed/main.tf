data "aws_caller_identity" "current" {}

locals {
  name         = "jimmy-${var.environment}"
  service      = "${local.name}-research-feed"
  account_id   = data.aws_caller_identity.current.account_id
  state_bucket = "jimmy-${var.environment}-state-${local.account_id}"
  boundary     = "arn:aws:iam::${local.account_id}:policy/jimmy-${var.environment}-workflow-permissions-boundary"
  container    = "worker"
}

data "terraform_remote_state" "storage" {
  backend = "s3"
  config  = { bucket = local.state_bucket, key = "storage/terraform.tfstate", region = var.region }
}

data "terraform_remote_state" "database" {
  backend = "s3"
  config  = { bucket = local.state_bucket, key = "database/terraform.tfstate", region = var.region }
}

data "terraform_remote_state" "investor_profile" {
  backend = "s3"
  config  = { bucket = local.state_bucket, key = "investor-profile/terraform.tfstate", region = var.region }
}

locals {
  bucket_arn = data.terraform_remote_state.storage.outputs.documents_bucket_arn
  db         = data.terraform_remote_state.database.outputs
  # The Anthropic and Bigdata.com keys are shared with the investor-profile service.
  anthropic_secret_arn = data.terraform_remote_state.investor_profile.outputs.anthropic_secret_id
  bigdata_secret_arn   = data.terraform_remote_state.investor_profile.outputs.bigdata_secret_id
}

# --- Gmail tokens and the Google OAuth client ------------------------------------------------------------

resource "aws_kms_key" "tokens" {
  description             = "Encrypts stored Gmail refresh tokens (${local.service})"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}

resource "aws_kms_alias" "tokens" {
  name          = "alias/${local.service}"
  target_key_id = aws_kms_key.tokens.key_id
}

# Filled by the deploy workflow from the GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET GitHub secrets.
resource "aws_secretsmanager_secret" "google" {
  name                    = "${local.name}-google-oauth-client"
  description             = "Google OAuth client for Gmail access ({client_id, client_secret})"
  recovery_window_in_days = 7
}

# --- Sync queue --------------------------------------------------------------------------------------------

resource "aws_sqs_queue" "syncs_dlq" {
  name                      = "${local.service}-syncs-dlq"
  message_retention_seconds = 14 * 24 * 3600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "syncs" {
  name                       = "${local.service}-syncs"
  visibility_timeout_seconds = 180
  message_retention_seconds  = 4 * 24 * 3600
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.syncs_dlq.arn
    maxReceiveCount     = 3
  })
}

# --- Worker image and compute --------------------------------------------------------------------------

resource "aws_ecr_repository" "worker" {
  name                 = "${local.service}-runtime"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecs_cluster" "worker" {
  name = "${local.service}-worker"
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/aws/ecs/${local.service}-worker"
  retention_in_days = 30
}

data "aws_iam_policy_document" "ecs_tasks_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "execution" {
  name                 = "${local.service}-execution"
  assume_role_policy   = data.aws_iam_policy_document.ecs_tasks_assume.json
  permissions_boundary = local.boundary
}

resource "aws_iam_role_policy" "execution" {
  name = "execution"
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
      {
        Effect   = "Allow"
        Action   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
        Resource = aws_ecr_repository.worker.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.worker.arn}:*"
      },
    ]
  })
}

resource "aws_iam_role" "worker" {
  name                 = "${local.service}-worker"
  assume_role_policy   = data.aws_iam_policy_document.ecs_tasks_assume.json
  permissions_boundary = local.boundary
}

resource "aws_iam_role_policy" "worker" {
  name = "worker"
  role = aws_iam_role.worker.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = "${local.bucket_arn}/runs/*" },
      {
        Effect = "Allow"
        Action = ["secretsmanager:GetSecretValue"]
        Resource = [
          aws_secretsmanager_secret.google.arn, local.anthropic_secret_arn, local.bigdata_secret_arn,
          local.db.master_secret_arn,
        ]
      },
      { Effect = "Allow", Action = ["kms:Decrypt"], Resource = aws_kms_key.tokens.arn },
    ]
  })
}

resource "aws_ecs_task_definition" "worker" {
  family                   = "${local.service}-worker"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 1024
  memory                   = 2048
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.worker.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  container_definitions = jsonencode([
    {
      name      = local.container
      image     = "${aws_ecr_repository.worker.repository_url}:${var.release}"
      essential = true
      environment = [
        { name = "AWS_REGION", value = var.region },
        { name = "DOCUMENTS_BUCKET", value = data.terraform_remote_state.storage.outputs.documents_bucket },
        { name = "DB_HOST", value = local.db.cluster_endpoint },
        { name = "DB_NAME", value = local.db.database_name },
        { name = "DB_SECRET_ARN", value = local.db.master_secret_arn },
        { name = "ANTHROPIC_SECRET_ARN", value = local.anthropic_secret_arn },
        { name = "BIGDATA_SECRET_ARN", value = local.bigdata_secret_arn },
        { name = "GOOGLE_SECRET_ARN", value = aws_secretsmanager_secret.google.arn },
        { name = "TOKEN_KMS_KEY_ARN", value = aws_kms_key.tokens.arn },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.worker.name
          awslogs-region        = var.region
          awslogs-stream-prefix = "sync"
        }
      }
    }
  ])
}

# --- Dispatcher: SQS -> ecs:RunTask (one Fargate task per sync) -----------------------------------------

data "archive_file" "dispatcher" {
  type        = "zip"
  source_dir  = "${path.module}/../../../services/research-feed/dispatcher"
  output_path = "${path.module}/.build/dispatcher.zip"
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "dispatcher" {
  name                 = "${local.service}-dispatch-api"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume.json
  permissions_boundary = local.boundary
}

resource "aws_cloudwatch_log_group" "dispatcher" {
  name              = "/aws/lambda/${local.service}-dispatch-api"
  retention_in_days = 30
}

resource "aws_iam_role_policy" "dispatcher" {
  name = "dispatcher"
  role = aws_iam_role.dispatcher.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
        Resource = aws_sqs_queue.syncs.arn
      },
      {
        Effect   = "Allow"
        Action   = ["ecs:RunTask"]
        Resource = "arn:aws:ecs:${var.region}:${local.account_id}:task-definition/${aws_ecs_task_definition.worker.family}:*"
      },
      {
        Effect   = "Allow"
        Action   = ["iam:PassRole"]
        Resource = [aws_iam_role.execution.arn, aws_iam_role.worker.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.dispatcher.arn}:*"
      },
    ]
  })
}

resource "aws_lambda_function" "dispatcher" {
  function_name    = "${local.service}-dispatch-api"
  role             = aws_iam_role.dispatcher.arn
  runtime          = "python3.13"
  handler          = "handler.handler"
  filename         = data.archive_file.dispatcher.output_path
  source_code_hash = data.archive_file.dispatcher.output_base64sha256
  timeout          = 60
  memory_size      = 256
  environment {
    variables = {
      CLUSTER_ARN       = aws_ecs_cluster.worker.arn
      TASK_DEFINITION   = aws_ecs_task_definition.worker.family
      CONTAINER_NAME    = local.container
      SUBNET_IDS        = join(",", local.db.worker_subnet_ids)
      SECURITY_GROUP_ID = local.db.worker_security_group_id
    }
  }
  depends_on = [aws_cloudwatch_log_group.dispatcher, aws_iam_role_policy.dispatcher]
}

resource "aws_lambda_event_source_mapping" "syncs" {
  event_source_arn = aws_sqs_queue.syncs.arn
  function_name    = aws_lambda_function.dispatcher.arn
  batch_size       = 1
}
