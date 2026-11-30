output "run_queue_url" {
  description = "SQS queue the API sends runs to."
  value       = aws_sqs_queue.runs.url
}

output "run_queue_arn" {
  description = "ARN of the run queue."
  value       = aws_sqs_queue.runs.arn
}

output "ecr_repository_url" {
  description = "Where the deploy workflow pushes the worker image."
  value       = aws_ecr_repository.worker.repository_url
}

output "anthropic_secret_id" {
  description = "Secret the deploy workflow fills with the Anthropic API key."
  value       = aws_secretsmanager_secret.anthropic.id
}

output "bigdata_secret_id" {
  description = "Secret the deploy workflow fills with the Bigdata.com API key."
  value       = aws_secretsmanager_secret.bigdata.id
}
