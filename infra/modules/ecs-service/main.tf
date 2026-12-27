# One backend service on Fargate. It starts at 0 tasks: the gateway Lambda starts it on the first request, and the
# service sets itself back to 0 after 90 idle minutes.
#
# Every service can reach the database, encrypt and decrypt plug-in keys, and stop itself. Anything more goes in
# `extra_policy_json`.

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
  repository  = coalesce(var.repository, var.name)
  full_name   = "jimmy-${var.environment}-${var.name}"
  account_id  = data.aws_caller_identity.current.account_id
  region      = data.aws_region.current.region
  service_arn = "arn:aws:ecs:${local.region}:${local.account_id}:service/${var.platform.cluster_name}/${local.full_name}"
}

resource "aws_cloudwatch_log_group" "service" {
  name              = "/ecs/${local.full_name}"
  retention_in_days = 30
}

resource "aws_service_discovery_service" "service" {
  name = var.name

  dns_config {
    namespace_id = var.platform.namespace_id
    dns_records {
      type = "A"
      ttl  = 5
    }
  }
}

resource "aws_ecs_task_definition" "service" {
  family                   = local.full_name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.cpu
  memory                   = var.memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }

  container_definitions = jsonencode([{
    name         = var.name
    image        = "${var.platform.repository_urls[local.repository]}:${var.release}"
    essential    = true
    command      = var.command
    portMappings = [{ containerPort = 8000 }]

    environment = [for key, value in merge({
      AWS_DEFAULT_REGION = local.region
      ECS_CLUSTER        = var.platform.cluster_name
      ECS_SERVICE        = local.full_name
      KMS_KEY_ID         = var.platform.plugin_keys_kms_arn
      DB_SECRET_ARN      = var.platform.database_secret_arn
      PGHOST             = var.platform.database_host
      PGDATABASE         = var.platform.database_name
      PGSSLMODE          = "require"
    }, var.extra_environment) : { name = key, value = value }]

    # The service gets its network address only once this passes
    healthCheck = {
      command     = ["CMD", "python", "-c", "import urllib.request as r; r.urlopen('http://localhost:8000/health', timeout=2)"]
      interval    = 5
      timeout     = 3
      retries     = 3
      startPeriod = 90
    }

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.service.name
        awslogs-region        = local.region
        awslogs-stream-prefix = "ecs"
      }
    }
  }])
}

resource "aws_ecs_service" "service" {
  name            = local.full_name
  cluster         = var.platform.cluster_arn
  task_definition = aws_ecs_task_definition.service.arn
  launch_type     = "FARGATE"
  desired_count   = 0

  network_configuration {
    subnets          = var.platform.public_subnet_ids
    security_groups  = [var.platform.services_security_group_id]
    assign_public_ip = true
  }

  service_registries {
    registry_arn = aws_service_discovery_service.service.arn
  }

  # The gateway and the service itself change this, not Terraform
  lifecycle {
    ignore_changes = [desired_count]
  }

  depends_on = [aws_iam_role_policy.execution, aws_iam_role_policy.task]
}

# --- Permissions ---

data "aws_iam_policy_document" "ecs_tasks" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

# Used by ECS to start the task
resource "aws_iam_role" "execution" {
  name                 = "${local.full_name}-execution"
  assume_role_policy   = data.aws_iam_policy_document.ecs_tasks.json
  permissions_boundary = "arn:aws:iam::${local.account_id}:policy/jimmy-${var.environment}-boundary"
}

data "aws_iam_policy_document" "execution" {
  statement {
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
    resources = ["arn:aws:ecr:${local.region}:${local.account_id}:repository/jimmy-${var.environment}-${local.repository}"]
  }

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.service.arn}:*"]
  }
}

resource "aws_iam_role_policy" "execution" {
  name   = "execution"
  role   = aws_iam_role.execution.id
  policy = data.aws_iam_policy_document.execution.json
}

# Used by the service's own code
resource "aws_iam_role" "task" {
  name                 = "${local.full_name}-task"
  assume_role_policy   = data.aws_iam_policy_document.ecs_tasks.json
  permissions_boundary = "arn:aws:iam::${local.account_id}:policy/jimmy-${var.environment}-boundary"
}

data "aws_iam_policy_document" "task" {
  source_policy_documents = var.extra_policy_json == null ? [] : [var.extra_policy_json]

  statement {
    actions   = ["ecs:UpdateService"]
    resources = [local.service_arn]
  }

  statement {
    actions   = ["kms:Encrypt", "kms:Decrypt"]
    resources = [var.platform.plugin_keys_kms_arn]
  }

  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.platform.database_secret_arn]
  }
}

resource "aws_iam_role_policy" "task" {
  name   = "task"
  role   = aws_iam_role.task.id
  policy = data.aws_iam_policy_document.task.json
}
