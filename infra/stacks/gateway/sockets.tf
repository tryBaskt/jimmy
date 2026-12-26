# The WebSocket connections that tell open pages when something is new. The Lambda passes each connection on to the service,
# which checks its pass, because API Gateway can't check Cognito logins here.

resource "aws_apigatewayv2_api" "sockets" {
  name                       = "${local.name}-sockets"
  protocol_type              = "WEBSOCKET"
  route_selection_expression = "$request.body.action"
}

resource "aws_apigatewayv2_integration" "sockets" {
  api_id           = aws_apigatewayv2_api.sockets.id
  integration_type = "AWS_PROXY"
  integration_uri  = aws_lambda_function.gateway.invoke_arn
}

resource "aws_apigatewayv2_route" "sockets" {
  for_each  = toset(["$connect", "$disconnect"])
  api_id    = aws_apigatewayv2_api.sockets.id
  route_key = each.key
  target    = "integrations/${aws_apigatewayv2_integration.sockets.id}"
}

resource "aws_apigatewayv2_stage" "sockets" {
  api_id      = aws_apigatewayv2_api.sockets.id
  name        = "live"
  auto_deploy = true
}

resource "aws_lambda_permission" "sockets" {
  function_name = aws_lambda_function.gateway.function_name
  action        = "lambda:InvokeFunction"
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.sockets.execution_arn}/*"
}
