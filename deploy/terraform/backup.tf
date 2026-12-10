# Media volume snapshots (Combined DB + media RPO <= 1 h):
#  - two hourly schedules offset by 30 minutes = one snapshot every 30 minutes,
#    kept media_snapshot_retain_hours;
#  - one daily snapshot kept media_daily_snapshot_retain_days, copied to the DR
#    region when enable_cross_region_backup is set.
# The database side is RDS automated backups + PITR (database.tf): transaction
# logs every 5 minutes, retention var.db_backup_retention_days.
# Restore pairs a media snapshot (start time Ts) with a DB PITR to Ts - 2 min;
# see docs/DEPLOYMENT-AWS-STAGING-RUNBOOK.md.
resource "aws_dlm_lifecycle_policy" "media" {
  description        = "${local.name} media volume snapshots"
  execution_role_arn = aws_iam_role.dlm.arn
  state              = "ENABLED"

  policy_details {
    resource_types = ["VOLUME"]
    target_tags = {
      SnapshotGroup = "${local.name}-media"
    }

    schedule {
      name      = "half-hourly-a"
      copy_tags = true
      create_rule {
        interval      = 1
        interval_unit = "HOURS"
        times         = ["00:00"]
      }
      retain_rule {
        count = var.media_snapshot_retain_hours
      }
      tags_to_add = { Schedule = "half-hourly" }
    }

    schedule {
      name      = "half-hourly-b"
      copy_tags = true
      create_rule {
        interval      = 1
        interval_unit = "HOURS"
        times         = ["00:30"]
      }
      retain_rule {
        count = var.media_snapshot_retain_hours
      }
      tags_to_add = { Schedule = "half-hourly" }
    }

    schedule {
      name      = "daily"
      copy_tags = true
      create_rule {
        interval      = 24
        interval_unit = "HOURS"
        times         = ["01:45"]
      }
      retain_rule {
        count = var.media_daily_snapshot_retain_days
      }
      tags_to_add = { Schedule = "daily" }

      dynamic "cross_region_copy_rule" {
        for_each = var.enable_cross_region_backup ? [1] : []
        content {
          target    = var.dr_region
          encrypted = true
          cmk_arn   = aws_kms_key.dr[0].arn
          copy_tags = true
          retain_rule {
            interval      = var.media_daily_snapshot_retain_days
            interval_unit = "DAYS"
          }
        }
      }
    }
  }
}

# DLM needs the data keys to snapshot and copy encrypted volumes.
data "aws_iam_policy_document" "dlm_kms" {
  statement {
    actions   = ["kms:CreateGrant", "kms:Decrypt", "kms:DescribeKey", "kms:Encrypt", "kms:GenerateDataKey*", "kms:ReEncrypt*"]
    resources = concat([aws_kms_key.env.arn], var.enable_cross_region_backup ? [aws_kms_key.dr[0].arn] : [])
  }
}

resource "aws_iam_role_policy" "dlm_kms" {
  name   = "${local.name}-dlm-kms"
  role   = aws_iam_role.dlm.id
  policy = data.aws_iam_policy_document.dlm_kms.json
}
