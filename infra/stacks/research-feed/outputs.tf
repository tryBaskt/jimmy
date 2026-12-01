output "sync_queue_url" {
  description = "SQS queue the API sends syncs to."
  value       = aws_sqs_queue.syncs.url
}

output "sync_queue_arn" {
  description = "ARN of the sync queue."
  value       = aws_sqs_queue.syncs.arn
}

output "token_kms_key_arn" {
  description = "KMS key for Gmail refresh tokens."
  value       = aws_kms_key.tokens.arn
}

output "google_secret_id" {
  description = "Secret the deploy workflow fills with the Google OAuth client."
  value       = aws_secretsmanager_secret.google.id
}

output "ecr_repository_url" {
  description = "Where the deploy workflow pushes the worker image."
  value       = aws_ecr_repository.worker.repository_url
}
