# What every service shares: the network, the database, the ECS cluster, and the encryption key.

locals {
  name = "jimmy-${var.environment}"

  # One image repository each. Add a new service's name here first: its image is built before its own stack runs.
  services = ["api"]
}

resource "aws_ecs_cluster" "main" {
  name = local.name
}

# Gives each running service an address inside the network, such as api.jimmy-dev2.internal
resource "aws_service_discovery_private_dns_namespace" "main" {
  name = "${local.name}.internal"
  vpc  = aws_vpc.main.id
}

resource "aws_ecr_repository" "service" {
  for_each             = toset(local.services)
  name                 = "${local.name}-${each.key}"
  image_tag_mutability = "IMMUTABLE"
}

resource "aws_ecr_lifecycle_policy" "service" {
  for_each   = aws_ecr_repository.service
  repository = each.value.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 10 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 10 }
      action       = { type = "expire" }
    }]
  })
}

resource "aws_kms_key" "plugin_keys" {
  description         = "Encrypts users' plug-in API keys (${local.name})"
  enable_key_rotation = true
}

resource "aws_kms_alias" "plugin_keys" {
  name          = "alias/${local.name}-plugin-keys"
  target_key_id = aws_kms_key.plugin_keys.key_id
}
