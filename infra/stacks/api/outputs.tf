output "api_url" {
  description = "Base URL of the HTTP API (VITE_API_URL for the web app)."
  value       = aws_apigatewayv2_stage.default.invoke_url
}
