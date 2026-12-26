output "api_url" {
  value = aws_apigatewayv2_api.main.api_endpoint
}

output "socket_url" {
  value = aws_apigatewayv2_stage.sockets.invoke_url
}

# Passed through for the web app's build
output "user_pool_id" {
  value = var.user_pool_id
}

output "user_pool_client_id" {
  value = var.user_pool_client_id
}
