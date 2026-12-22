output "api_url" {
  value = aws_apigatewayv2_api.main.api_endpoint
}

# Passed through for the web app's build
output "user_pool_id" {
  value = var.user_pool_id
}

output "user_pool_client_id" {
  value = var.user_pool_client_id
}
