# DEP-01: staging SES recipient allowlist (IAM ses:Recipients), plan-only with a
# mocked AWS provider: no credentials, no API calls, no mail. Run with
#   terraform test   (from deploy/terraform, after terraform init -backend=false)
# Behavioural cases (allowed / unauthorised / mixed / no recipients) are in
# deploy/scripts/test_ses_policy.py against the policy rendered here.

mock_provider "aws" {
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
  mail_recipient_allowlist = ["tester-a@example.test", "tester-b@example.test"]
  monthly_budget_usd       = 70
  alert_email              = "alerts@example.test"
}

run "staging_policy_restricts_recipients" {
  command = plan
  assert {
    condition     = jsondecode(aws_iam_user_policy.ses_smtp.policy).Statement[0].Condition["StringEquals"]["ses:FromAddress"] == "no-reply@staging-mail.example.test"
    error_message = "From restriction missing"
  }
  assert {
    condition     = jsondecode(aws_iam_user_policy.ses_smtp.policy).Statement[0].Condition["ForAllValues:StringLike"]["ses:Recipients"] == ["tester-a@example.test", "tester-b@example.test"]
    error_message = "Allow is not limited to the recipient allowlist"
  }
  assert {
    condition     = jsondecode(aws_iam_user_policy.ses_smtp.policy).Statement[0].Condition["Null"]["ses:Recipients"] == "false"
    error_message = "Allow does not require ses:Recipients to be present"
  }
  assert {
    condition     = [for s in jsondecode(aws_iam_user_policy.ses_smtp.policy).Statement : s.Sid if s.Effect == "Deny"] == ["DenyRecipientsOutsideAllowlist", "DenySendWithoutRecipients"]
    error_message = "explicit Deny statements missing"
  }
  assert {
    condition     = jsondecode(aws_iam_user_policy.ses_smtp.policy).Statement[1].Condition["ForAnyValue:StringNotLike"]["ses:Recipients"] == ["tester-a@example.test", "tester-b@example.test"]
    error_message = "mixed-recipient Deny is not bound to the allowlist"
  }
}

run "production_policy_has_no_recipient_restriction" {
  command = plan
  variables {
    env                      = "production"
    app_hostname             = "app.example.test"
    mail_domain              = "mail.example.test"
    mail_from_address        = "no-reply@mail.example.test"
    mail_recipient_allowlist = []
  }
  assert {
    condition     = length(jsondecode(aws_iam_user_policy.ses_smtp.policy).Statement) == 1 && keys(jsondecode(aws_iam_user_policy.ses_smtp.policy).Statement[0].Condition) == ["StringEquals"]
    error_message = "production policy must only restrict the From address"
  }
}

run "staging_refuses_empty_allowlist" {
  command = plan
  variables {
    mail_recipient_allowlist = []
  }
  expect_failures = [var.mail_recipient_allowlist]
}

run "staging_refuses_missing_allowlist" {
  command = plan
  variables {
    mail_recipient_allowlist = null
  }
  expect_failures = [var.mail_recipient_allowlist]
}

run "staging_refuses_wildcard_entry" {
  command = plan
  variables {
    mail_recipient_allowlist = ["*@example.test"]
  }
  expect_failures = [var.mail_recipient_allowlist]
}

run "staging_refuses_question_mark_wildcard" {
  command = plan
  variables {
    mail_recipient_allowlist = ["tester-?@example.test"]
  }
  expect_failures = [var.mail_recipient_allowlist]
}

run "staging_refuses_uppercase_entry" {
  command = plan
  variables {
    mail_recipient_allowlist = ["Tester@example.test"]
  }
  expect_failures = [var.mail_recipient_allowlist]
}

run "production_refuses_an_allowlist" {
  command = plan
  variables {
    env                      = "production"
    mail_recipient_allowlist = ["tester-a@example.test"]
  }
  expect_failures = [var.mail_recipient_allowlist]
}
