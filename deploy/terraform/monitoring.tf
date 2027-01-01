resource "aws_sns_topic" "alerts" {
  name              = "${local.name}-alerts"
  kms_master_key_id = aws_kms_key.alerts.arn
}

data "aws_iam_policy_document" "alerts_topic" {
  statement {
    sid       = "AccountOwner"
    actions   = ["sns:GetTopicAttributes", "sns:SetTopicAttributes", "sns:AddPermission", "sns:RemovePermission", "sns:DeleteTopic", "sns:Subscribe", "sns:ListSubscriptionsByTopic", "sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
  }
  statement {
    sid       = "CloudWatchAlarms"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
  statement {
    sid       = "EventBridgeMediaSnapshotFailures"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }
    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_cloudwatch_event_rule.media_snapshot_failed.arn]
    }
  }
}

resource "aws_sns_topic_policy" "alerts" {
  arn    = aws_sns_topic.alerts.arn
  policy = data.aws_iam_policy_document.alerts_topic.json
}

resource "aws_sns_topic_subscription" "owner" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email # the Owner must confirm the subscription e-mail
}

# EC2: automatic recovery on host failure, reboot on instance status failure.
resource "aws_cloudwatch_metric_alarm" "ec2_system_recover" {
  alarm_name          = "${local.name}-ec2-system-check"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = { InstanceId = aws_instance.app.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  alarm_actions       = ["arn:aws:automate:${var.region}:ec2:recover", aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "ec2_instance_reboot" {
  alarm_name          = "${local.name}-ec2-instance-check"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_Instance"
  dimensions          = { InstanceId = aws_instance.app.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  alarm_actions       = ["arn:aws:automate:${var.region}:ec2:reboot", aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "rds_free_storage" {
  alarm_name          = "${local.name}-rds-free-storage"
  namespace           = "AWS/RDS"
  metric_name         = "FreeStorageSpace"
  dimensions          = { DBInstanceIdentifier = aws_db_instance.this.identifier }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 2 * 1024 * 1024 * 1024
  comparison_operator = "LessThanThreshold"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "app_memory" {
  alarm_name          = "${local.name}-app-memory"
  namespace           = "CWAgent"
  metric_name         = "mem_used_percent"
  dimensions          = { InstanceId = aws_instance.app.id }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 2
  threshold           = 85
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "breaching" # no metrics means the agent or the host is down
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

# --- Backups (DEP-02). DLM starts each scheduled snapshot "within one hour of
# its scheduled time", so the 30-minute cadence is not a guarantee: the actual
# recovery points are measured and alarmed on.
# 1. Every failed snapshot of this environment's media volume (EBS event).
resource "aws_cloudwatch_event_rule" "media_snapshot_failed" {
  name        = "${local.name}-media-snapshot-failed"
  description = "Failed snapshot of the ${local.name} media volume"
  event_pattern = jsonencode({
    source        = ["aws.ec2"]
    "detail-type" = ["EBS Snapshot Notification"]
    detail = {
      event  = ["createSnapshot"]
      result = ["failed"]
      source = [{ wildcard = "*:volume/${aws_ebs_volume.media.id}" }]
    }
  })
}

resource "aws_cloudwatch_event_target" "media_snapshot_failed" {
  rule = aws_cloudwatch_event_rule.media_snapshot_failed.name
  arn  = aws_sns_topic.alerts.arn
}

# 2. DLM's own metrics for the media policy (AWS/EBS, DLMPolicyId).
resource "aws_cloudwatch_metric_alarm" "dlm_snapshot_failed" {
  alarm_name          = "${local.name}-dlm-snapshot-failed"
  alarm_description   = "DLM could not create a media snapshot (includes failed retries)."
  namespace           = "AWS/EBS"
  metric_name         = "SnapshotsCreateFailed"
  dimensions          = { DLMPolicyId = aws_dlm_lifecycle_policy.media.id }
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "dlm_snapshot_missing" {
  alarm_name          = "${local.name}-dlm-snapshot-missing"
  alarm_description   = "No media snapshot completed by DLM for two consecutive hours."
  namespace           = "AWS/EBS"
  metric_name         = "SnapshotsCreateCompleted"
  dimensions          = { DLMPolicyId = aws_dlm_lifecycle_policy.media.id }
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

# 3. Measured recovery points, published every 5 minutes by the instance
#    (deploy/host/bin/lap-recovery-point, language-ai-backup-check.timer).
#    Missing data is breaching: a silent monitor is an alarm.
locals {
  recovery_point_alarms = {
    combined-rpo = { metric = "CombinedRecoveryPointAgeSeconds", op = "GreaterThanThreshold", threshold = 3600, description = "Combined DB + media recovery point older than 1 h (target RPO)." }
    db-rpo       = { metric = "DbRestoreLagSeconds", op = "GreaterThanThreshold", threshold = 900, description = "Database LatestRestorableTime older than 15 min (target RPO)." }
    pair-invalid = { metric = "RecoveryPairValid", op = "LessThanThreshold", threshold = 1, description = "No media snapshot pairs with the database restore window." }
    failed-24h   = { metric = "FailedSnapshots24h", op = "GreaterThanOrEqualToThreshold", threshold = 1, description = "A media snapshot failed in the last 24 h." }
    stale        = { metric = "StalePendingSnapshots", op = "GreaterThanOrEqualToThreshold", threshold = 1, description = "A media snapshot has been pending for more than 2 h." }
  }
}

resource "aws_cloudwatch_metric_alarm" "recovery_point" {
  for_each            = local.recovery_point_alarms
  alarm_name          = "${local.name}-backup-${each.key}"
  alarm_description   = each.value.description
  namespace           = "LAP/Backup"
  metric_name         = each.value.metric
  dimensions          = { Env = var.env }
  statistic           = each.value.metric == "RecoveryPairValid" ? "Minimum" : "Maximum"
  period              = 300
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  threshold           = each.value.threshold
  comparison_operator = each.value.op
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]
}

# Budget per environment, filtered on the Env cost-allocation tag (the Owner
# activates the "Env" and "Project" tags once in Billing > Cost allocation tags).
resource "aws_budgets_budget" "monthly" {
  name         = "${local.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = ["user:Env$${var.env}"]
  }

  dynamic "notification" {
    for_each = [50, 80, 100]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.alert_email]
    }
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}
