# One customer-managed key per environment: RDS storage and backups, EBS root
# and media volumes and their snapshots, SSM SecureString parameters, the
# release bucket. Production and staging never share a key, so the staging
# instance role cannot decrypt production secrets.
# Key policy: account root only (the AWS default form). Access is granted only
# through IAM policies (instance role, DLM role) - no implicit grants here.
resource "aws_kms_key" "env" {
  description             = "${local.name} data key"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AccountAdministration"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        # CloudWatch Logs encrypts only this environment's RDS log groups.
        Sid       = "CloudWatchLogsForRdsLogGroups"
        Effect    = "Allow"
        Principal = { Service = "logs.${var.region}.amazonaws.com" }
        Action    = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
        Resource  = "*"
        Condition = {
          ArnLike = { "kms:EncryptionContext:aws:logs:arn" = "arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/rds/instance/${local.name}/*" }
        }
      }
    ]
  })
}

resource "aws_kms_alias" "env" {
  name          = "alias/${local.name}"
  target_key_id = aws_kms_key.env.key_id
}

# Key in the DR region for replicated RDS backups and copied media snapshots.
resource "aws_kms_key" "dr" {
  count                   = var.enable_cross_region_backup ? 1 : 0
  provider                = aws.dr
  description             = "${local.name} DR copies"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AccountAdministration"
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
      Action    = "kms:*"
      Resource  = "*"
    }]
  })
}

resource "aws_kms_alias" "dr" {
  count         = var.enable_cross_region_backup ? 1 : 0
  provider      = aws.dr
  name          = "alias/${local.name}-dr"
  target_key_id = aws_kms_key.dr[0].key_id
}

# Alerts topic key. CloudWatch alarms and EventBridge can publish to an
# encrypted SNS topic only with a customer managed key that grants them
# GenerateDataKey/Decrypt (the AWS managed aws/sns key cannot be used:
# docs.aws.amazon.com/sns/latest/dg/sns-key-management.html). A separate key,
# so these services never get any use of the data key above.
resource "aws_kms_key" "alerts" {
  description             = "${local.name} alerts topic"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AccountAdministration"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid       = "CloudWatchAlarmsPublish"
        Effect    = "Allow"
        Principal = { Service = "cloudwatch.amazonaws.com" }
        Action    = ["kms:GenerateDataKey*", "kms:Decrypt"]
        Resource  = "*"
        Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
      },
      {
        # aws:SourceAccount/SourceArn are not supported for EventBridge-to-encrypted-topic (SNS docs).
        Sid       = "EventBridgePublish"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = ["kms:GenerateDataKey*", "kms:Decrypt"]
        Resource  = "*"
      }
    ]
  })
}

resource "aws_kms_alias" "alerts" {
  name          = "alias/${local.name}-alerts"
  target_key_id = aws_kms_key.alerts.key_id
}
