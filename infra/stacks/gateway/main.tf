# API Gateway checks the Cognito login, then the Lambda starts the right ECS service if needed and passes the request on.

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

  # First part of the path -> the service that handles it
  routes = {
    chats           = "api"
    email-accounts  = "api"
    events          = "api"
    notes           = "api"
    plugins         = "api"
    portfolios      = "api"
    research-papers = "api"
    user-profile    = "api"
    users           = "api"
    watchlist       = "api"
  }
}

# --- Lambda ---

data "archive_file" "gateway" {
  type        = "zip"
  source_file = "${path.module}/../../../services/gateway/handler.py"
  output_path = "${path.module}/.build/gateway.zip"
}

resource "aws_cloudwatch_log_group" "gateway" {
  name              = "/aws/lambda/${local.name}-gateway"
  retention_in_days = 30
}

resource "aws_lambda_function" "gateway" {
  function_name    = "${local.name}-gateway"
  filename         = data.archive_file.gateway.output_path
  source_code_hash = data.archive_file.gateway.output_base64sha256
  handler          = "handler.handler"
  runtime          = "python3.14"
  architectures    = ["arm64"]
  memory_size      = 256
  timeout          = 29
  role             = aws_iam_role.gateway.arn

  vpc_config {
    subnet_ids                  = local.platform.private_subnet_ids
    security_group_ids          = [local.platform.gateway_security_group_id]
    ipv6_allowed_for_dual_stack = true
  }

  environment {
    variables = {
      ECS_CLUSTER    = local.platform.cluster_name
      ROUTES         = jsonencode(local.routes)
      SERVICE_NAME   = "${local.name}-{service}"
      SERVICE_HOST   = "{service}.${local.platform.namespace_name}"
      SOCKET_SERVICE = "api"
    }
  }

  depends_on = [aws_cloudwatch_log_group.gateway, aws_iam_role_policy.gateway]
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

resource "aws_iam_role" "gateway" {
  name                 = "${local.name}-gateway"
  assume_role_policy   = data.aws_iam_policy_document.lambda.json
  permissions_boundary = "arn:aws:iam::${local.account_id}:policy/${local.name}-boundary"
}

data "aws_iam_policy_document" "gateway" {
  statement {
    actions   = ["ecs:DescribeServices", "ecs:UpdateService"]
    resources = ["arn:aws:ecs:${var.region}:${local.account_id}:service/${local.platform.cluster_name}/*"]
  }

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.gateway.arn}:*"]
  }

  # Lets Lambda attach the function to the network
  statement {
    actions = [
      "ec2:AssignPrivateIpAddresses",
      "ec2:CreateNetworkInterface",
      "ec2:DeleteNetworkInterface",
      "ec2:DescribeNetworkInterfaces",
      "ec2:DescribeSubnets",
      "ec2:UnassignPrivateIpAddresses",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "gateway" {
  name   = "gateway"
  role   = aws_iam_role.gateway.id
  policy = data.aws_iam_policy_document.gateway.json
}

# --- API Gateway ---

resource "aws_apigatewayv2_api" "main" {
  name          = local.name
  protocol_type = "HTTP"

  cors_configuration {
    allow_origins = [data.terraform_remote_state.stack["frontend"].outputs.url]
    allow_methods = ["GET", "POST", "PUT", "DELETE"]
    allow_headers = ["authorization", "content-type"]
    max_age       = 3600
  }
}

resource "aws_apigatewayv2_authorizer" "cognito" {
  api_id           = aws_apigatewayv2_api.main.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]

  jwt_configuration {
    issuer   = "https://cognito-idp.${var.region}.amazonaws.com/${var.user_pool_id}"
    audience = [var.user_pool_client_id]
  }
}

resource "aws_apigatewayv2_integration" "gateway" {
  api_id                 = aws_apigatewayv2_api.main.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.gateway.invoke_arn
  payload_format_version = "2.0"
}

# Not one ANY route: that would also ask browsers' CORS checks, which carry no login, to sign in
resource "aws_apigatewayv2_route" "gateway" {
  for_each           = toset(["GET", "POST", "PUT", "DELETE"])
  api_id             = aws_apigatewayv2_api.main.id
  route_key          = "${each.key} /{path+}"
  target             = "integrations/${aws_apigatewayv2_integration.gateway.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.main.id
  name        = "$default"
  auto_deploy = true
}

resource "aws_lambda_permission" "api_gateway" {
  function_name = aws_lambda_function.gateway.function_name
  action        = "lambda:InvokeFunction"
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.main.execution_arn}/*"
}
