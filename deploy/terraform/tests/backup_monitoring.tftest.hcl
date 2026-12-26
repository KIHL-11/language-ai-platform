# DEP-02: backup monitoring contract, plan only with a mocked AWS provider
# (no credentials, no API calls, nothing created).
#   terraform test   (from deploy/terraform)

mock_provider "aws" {
  override_resource {
    override_during = plan
    target          = aws_sns_topic.alerts
    values          = { arn = "arn:aws:sns:eu-central-1:111122223333:lap-staging-alerts" }
  }
  override_resource {
    override_during = plan
    target          = aws_kms_key.alerts
    values          = { arn = "arn:aws:kms:eu-central-1:111122223333:key/00000000-0000-0000-0000-000000000001", key_id = "00000000-0000-0000-0000-000000000001" }
  }
  override_resource {
    override_during = plan
    target          = aws_ebs_volume.media
    values          = { id = "vol-0123456789abcdef0", arn = "arn:aws:ec2:eu-central-1:111122223333:volume/vol-0123456789abcdef0" }
  }
  override_resource {
    override_during = plan
    target          = aws_cloudwatch_event_rule.media_snapshot_failed
    values          = { arn = "arn:aws:events:eu-central-1:111122223333:rule/lap-staging-media-snapshot-failed" }
  }
  override_data {
    target = data.aws_availability_zones.available
    values = { names = ["eu-central-1a", "eu-central-1b", "eu-central-1c"] }
  }
  override_data {
    target = data.aws_caller_identity.current
    values = { account_id = "111122223333" }
  }
  override_data {
    target = data.aws_ssm_parameter.ubuntu_ami
    values = { value = "ami-00000000000000000" }
  }
  override_data {
    target = data.aws_iam_policy_document.ec2_assume
    values = { json = "{}" }
  }
  override_data {
    target = data.aws_iam_policy_document.app
    values = { json = "{}" }
  }
  override_data {
    target = data.aws_iam_policy_document.dlm_assume
    values = { json = "{}" }
  }
  override_data {
    target = data.aws_iam_policy_document.dlm_kms
    values = { json = "{}" }
  }
}

mock_provider "aws" {
  alias = "dr"
}

variables {
  env                      = "staging"
  app_hostname             = "staging.example.test"
  mail_domain              = "staging-mail.example.test"
  mail_from_address        = "no-reply@staging-mail.example.test"
  mail_recipient_allowlist = ["tester-a@example.test"]
  monthly_budget_usd       = 70
  alert_email              = "alerts@example.test"
}

run "backup_monitoring" {
  command = plan

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.recovery_point["combined-rpo"].threshold == 3600 &&
      aws_cloudwatch_metric_alarm.recovery_point["combined-rpo"].metric_name == "CombinedRecoveryPointAgeSeconds" &&
      aws_cloudwatch_metric_alarm.recovery_point["db-rpo"].threshold == 900 &&
      aws_cloudwatch_metric_alarm.recovery_point["pair-invalid"].comparison_operator == "LessThanThreshold"
    )
    error_message = "recovery point alarms do not match the targets (combined 1 h, DB 15 min)"
  }
  assert {
    condition     = length(aws_cloudwatch_metric_alarm.recovery_point) == 5 && alltrue([for a in aws_cloudwatch_metric_alarm.recovery_point : a.treat_missing_data == "breaching" && a.dimensions["Env"] == "staging" && a.namespace == "LAP/Backup"])
    error_message = "every recovery point alarm must treat missing data as breaching"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.dlm_snapshot_missing.treat_missing_data == "breaching" && aws_cloudwatch_metric_alarm.dlm_snapshot_failed.metric_name == "SnapshotsCreateFailed"
    error_message = "DLM alarms missing or not fail-closed"
  }
  assert {
    condition     = jsondecode(aws_cloudwatch_event_rule.media_snapshot_failed.event_pattern).detail.result == ["failed"] && jsondecode(aws_cloudwatch_event_rule.media_snapshot_failed.event_pattern).detail.source[0].wildcard == "*:volume/${aws_ebs_volume.media.id}"
    error_message = "snapshot failure rule does not target this environment's media volume"
  }
  assert {
    condition     = aws_sns_topic.alerts.kms_master_key_id == aws_kms_key.alerts.arn
    error_message = "alerts topic must use the customer managed alerts key (aws/sns blocks CloudWatch and EventBridge)"
  }
  assert {
    condition     = contains([for s in jsondecode(aws_kms_key.alerts.policy).Statement : s.Principal], { Service = "cloudwatch.amazonaws.com" }) && contains([for s in jsondecode(aws_kms_key.alerts.policy).Statement : s.Principal], { Service = "events.amazonaws.com" })
    error_message = "alerts key does not grant CloudWatch and EventBridge"
  }
}
