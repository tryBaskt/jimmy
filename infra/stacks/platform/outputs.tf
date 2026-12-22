# Read by the other stacks

output "cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "cluster_arn" {
  value = aws_ecs_cluster.main.arn
}

output "namespace_id" {
  value = aws_service_discovery_private_dns_namespace.main.id
}

output "namespace_name" {
  value = aws_service_discovery_private_dns_namespace.main.name
}

output "repository_urls" {
  value = { for name, repository in aws_ecr_repository.service : name => repository.repository_url }
}

output "public_subnet_ids" {
  value = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  value = aws_subnet.private[*].id
}

output "gateway_security_group_id" {
  value = aws_security_group.gateway.id
}

output "services_security_group_id" {
  value = aws_security_group.services.id
}

output "database_host" {
  value = aws_rds_cluster.main.endpoint
}

output "database_cluster_arn" {
  value = aws_rds_cluster.main.arn
}

output "database_name" {
  value = aws_rds_cluster.main.database_name
}

output "database_secret_arn" {
  value = aws_rds_cluster.main.master_user_secret[0].secret_arn
}

output "plugin_keys_kms_arn" {
  value = aws_kms_key.plugin_keys.arn
}
