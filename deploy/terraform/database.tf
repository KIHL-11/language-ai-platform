resource "aws_db_subnet_group" "this" {
  name       = local.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_parameter_group" "pg16" {
  name   = "${local.name}-pg16"
  family = "postgres16"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "log_min_duration_statement"
    value = "1000"
  }
  parameter {
    name  = "log_connections"
    value = "1"
  }
}

resource "aws_cloudwatch_log_group" "rds" {
  for_each          = toset(["postgresql", "upgrade"])
  name              = "/aws/rds/instance/${local.name}/${each.value}"
  retention_in_days = 30 # staging cost choice; production may raise it (accepted CKV_AWS_338)
  kms_key_id        = aws_kms_key.env.arn
}

resource "aws_db_instance" "this" {
  depends_on     = [aws_cloudwatch_log_group.rds]
  identifier     = local.name
  engine         = "postgres"
  engine_version = "16"
  instance_class = var.db_instance_class

  allocated_storage     = var.db_allocated_storage_gib
  max_allocated_storage = var.db_max_allocated_storage_gib
  storage_type          = "gp3"
  storage_encrypted     = true
  kms_key_id            = aws_kms_key.env.arn

  db_name                       = "lap_admin" # maintenance database; the app database is created by the role script
  username                      = "lap_master"
  manage_master_user_password   = true # RDS keeps it in Secrets Manager; the app never holds it
  master_user_secret_kms_key_id = aws_kms_key.env.arn

  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false
  multi_az               = false
  parameter_group_name   = aws_db_parameter_group.pg16.name

  backup_retention_period  = var.db_backup_retention_days
  backup_window            = "01:00-01:30"
  maintenance_window       = "sun:02:00-sun:03:00"
  copy_tags_to_snapshot    = true
  delete_automated_backups = false

  auto_minor_version_upgrade      = true
  allow_major_version_upgrade     = false
  deletion_protection             = var.db_deletion_protection
  skip_final_snapshot             = var.env == "staging"
  final_snapshot_identifier       = var.env == "staging" ? null : "${local.name}-final"
  performance_insights_enabled    = false
  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]
  apply_immediately               = false
}

# Cross-region replication of automated backups (snapshots + transaction logs).
resource "aws_db_instance_automated_backups_replication" "dr" {
  count                  = var.enable_cross_region_backup ? 1 : 0
  provider               = aws.dr
  source_db_instance_arn = aws_db_instance.this.arn
  kms_key_id             = aws_kms_key.dr[0].arn
  retention_period       = var.db_backup_retention_days
}
