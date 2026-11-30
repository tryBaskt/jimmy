output "vpc_id" {
  description = "VPC for workers and the database."
  value       = aws_vpc.main.id
}

output "worker_subnet_ids" {
  description = "Public subnets for Fargate workers."
  value       = aws_subnet.public[*].id
}

output "worker_security_group_id" {
  description = "Security group for Fargate workers (allowed to reach the database)."
  value       = aws_security_group.worker.id
}

output "cluster_arn" {
  description = "Aurora cluster ARN (RDS Data API resource)."
  value       = aws_rds_cluster.main.arn
}

output "cluster_endpoint" {
  description = "Aurora writer endpoint."
  value       = aws_rds_cluster.main.endpoint
}

output "database_name" {
  description = "Application database name."
  value       = aws_rds_cluster.main.database_name
}

output "master_secret_arn" {
  description = "RDS-managed secret with the database username and password."
  value       = aws_rds_cluster.main.master_user_secret[0].secret_arn
}
