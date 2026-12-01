data "aws_caller_identity" "current" {}

locals {
  name         = "jimmy-${var.environment}"
  function     = "${local.name}-web-api"
  account_id   = data.aws_caller_identity.current.account_id
  state_bucket = "jimmy-${var.environment}-state-${local.account_id}"
  boundary     = "arn:aws:iam::${local.account_id}:policy/jimmy-${var.environment}-workflow-permissions-boundary"
  services     = "${path.module}/../../../services"
}

data "terraform_remote_state" "auth" {
  backend = "s3"
  config  = { bucket = local.state_bucket, key = "auth/terraform.tfstate", region = var.region }
}

data "terraform_remote_state" "frontend" {
  backend = "s3"
  config  = { bucket = local.state_bucket, key = "frontend/terraform.tfstate", region = var.region }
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

data "terraform_remote_state" "research_feed" {
  backend = "s3"
  config  = { bucket = local.state_bucket, key = "research-feed/terraform.tfstate", region = var.region }
}

locals {
  db    = data.terraform_remote_state.database.outputs
  queue = data.terraform_remote_state.investor_profile.outputs
  feed  = data.terraform_remote_state.research_feed.outputs
}

# --- Lambda --------------------------------------------------------------------------------------------

# The API code plus every service's migrations, which it applies on cold start (api/migrations/<service>/).
data "archive_file" "api" {
  type        = "zip"
  output_path = "${path.module}/.build/api.zip"

  dynamic "source" {
    for_each = fileset("${local.services}/api/src", "api/*.py")
    content {
      content  = file("${local.services}/api/src/${source.value}")
      filename = source.value
    }
  }

  dynamic "source" {
    for_each = fileset(local.services, "{investor-profile,research-feed}/migrations/*.sql")
    content {
      content  = file("${local.services}/${source.value}")
      filename = "api/migrations/${replace(source.value, "/migrations/", "/")}"
    }
  }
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

resource "aws_iam_role" "api" {
  name                 = local.function
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume.json
  permissions_boundary = local.boundary
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${local.function}"
  retention_in_days = 30
}

resource "aws_iam_role_policy" "api" {
  name = "api"
  role = aws_iam_role.api.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["rds-data:ExecuteStatement"], Resource = local.db.cluster_arn },
      { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = local.db.master_secret_arn },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:GetObject"]
        Resource = "${data.terraform_remote_state.storage.outputs.documents_bucket_arn}/runs/*"
      },
      { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = [local.queue.run_queue_arn, local.feed.sync_queue_arn] },
      { Effect = "Allow", Action = ["kms:Encrypt"], Resource = local.feed.token_kms_key_arn },
      { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = local.feed.google_secret_id },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.api.arn}:*"
      },
    ]
  })
}

resource "aws_lambda_function" "api" {
  function_name    = local.function
  role             = aws_iam_role.api.arn
  runtime          = "python3.13"
  handler          = "api.handler.handler"
  filename         = data.archive_file.api.output_path
  source_code_hash = data.archive_file.api.output_base64sha256
  timeout          = 29 # API Gateway's limit; allows for a paused database waking up
  memory_size      = 512
  environment {
    variables = {
      DB_CLUSTER_ARN    = local.db.cluster_arn
      DB_SECRET_ARN     = local.db.master_secret_arn
      DB_NAME           = local.db.database_name
      DOCUMENTS_BUCKET  = data.terraform_remote_state.storage.outputs.documents_bucket
      RUN_QUEUE_URL     = local.queue.run_queue_url
      SYNC_QUEUE_URL    = local.feed.sync_queue_url
      TOKEN_KMS_KEY_ARN = local.feed.token_kms_key_arn
      GOOGLE_SECRET_ARN = local.feed.google_secret_id
      WEB_URL           = data.terraform_remote_state.frontend.outputs.url
      API_URL           = aws_apigatewayv2_api.web.api_endpoint
    }
  }
  depends_on = [aws_cloudwatch_log_group.api, aws_iam_role_policy.api]
}

# --- HTTP API with Cognito sign-in ----------------------------------------------------------------------

resource "aws_apigatewayv2_api" "web" {
  name          = "${local.name}-web-api"
  protocol_type = "HTTP"
  cors_configuration {
    allow_origins = [data.terraform_remote_state.frontend.outputs.url]
    allow_methods = ["GET", "POST"]
    allow_headers = ["authorization", "content-type"]
    max_age       = 3600
  }
}

resource "aws_apigatewayv2_authorizer" "cognito" {
  api_id           = aws_apigatewayv2_api.web.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  jwt_configuration {
    issuer   = "https://cognito-idp.${var.region}.amazonaws.com/${data.terraform_remote_state.auth.outputs.user_pool_id}"
    audience = [data.terraform_remote_state.auth.outputs.user_pool_client_id]
  }
}

resource "aws_apigatewayv2_integration" "api" {
  api_id                 = aws_apigatewayv2_api.web.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "routes" {
  for_each = toset([
    "POST /documents", "POST /runs", "GET /runs/active", "GET /runs/{id}", "GET /profile",
    "GET /gmail/connect", "GET /feed/status", "POST /feed/refresh", "GET /feed/sync/{id}", "GET /feed",
    "GET /feed/items/{id}",
  ])
  api_id             = aws_apigatewayv2_api.web.id
  route_key          = each.value
  target             = "integrations/${aws_apigatewayv2_integration.api.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

# Google redirects the browser here after consent, so it cannot carry a sign-in token; the handler checks the
# one-time `state` instead.
resource "aws_apigatewayv2_route" "gmail_callback" {
  api_id    = aws_apigatewayv2_api.web.id
  route_key = "GET /gmail/callback"
  target    = "integrations/${aws_apigatewayv2_integration.api.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.web.id
  name        = "$default"
  auto_deploy = true
}

resource "aws_lambda_permission" "api_gateway" {
  statement_id  = "AllowApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.web.execution_arn}/*/*"
}
