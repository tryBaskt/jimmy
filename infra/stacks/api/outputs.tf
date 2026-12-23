output "google_secret_id" {
  value = aws_secretsmanager_secret.google.id
}

output "microsoft_secret_id" {
  value = aws_secretsmanager_secret.microsoft.id
}
