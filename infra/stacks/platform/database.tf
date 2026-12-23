# Aurora Serverless v2. Pauses after 90 minutes without connections, and takes about 15 seconds to wake up.

resource "aws_db_subnet_group" "main" {
  name       = local.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_rds_cluster" "main" {
  cluster_identifier          = local.name
  engine                      = "aurora-postgresql"
  engine_version              = "17.12"
  database_name               = "jimmy"
  master_username             = "jimmy_admin"
  manage_master_user_password = true # RDS keeps it in Secrets Manager and changes it every 7 days
  enable_http_endpoint        = true # the Data API, for Lambdas outside the network
  storage_encrypted           = true
  db_subnet_group_name        = aws_db_subnet_group.main.name
  vpc_security_group_ids      = [aws_security_group.database.id]
  backup_retention_period     = 7
  deletion_protection         = true
  final_snapshot_identifier   = "${local.name}-final"
  copy_tags_to_snapshot       = true

  serverlessv2_scaling_configuration {
    min_capacity             = 0
    max_capacity             = var.database_max_acu
    seconds_until_auto_pause = 90 * 60
  }
}

resource "aws_rds_cluster_instance" "writer" {
  identifier         = "${local.name}-writer"
  cluster_identifier = aws_rds_cluster.main.id
  instance_class     = "db.serverless"
  engine             = aws_rds_cluster.main.engine
  engine_version     = aws_rds_cluster.main.engine_version
}
