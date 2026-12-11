# --- EC2 instance role: SSM Session Manager, read THIS environment's app
# secrets, read release artifacts. No RDS, IAM, EC2 or KMS administration and
# no access to the migration-owner secret path (/lap/<env>/owner/*).
data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "app" {
  name               = "${local.name}-app"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

resource "aws_iam_role_policy_attachment" "app_ssm_core" {
  role       = aws_iam_role.app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy_attachment" "app_cloudwatch_agent" {
  role       = aws_iam_role.app.name
  policy_arn = "arn:aws:iam::aws:policy/CloudWatchAgentServerPolicy"
}

data "aws_iam_policy_document" "app" {
  statement {
    sid       = "ReadOwnAppSecrets"
    actions   = ["ssm:GetParametersByPath", "ssm:GetParameters", "ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter/lap/${var.env}/app", "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter/lap/${var.env}/app/*"]
  }
  statement {
    sid       = "DecryptOwnKeyViaSsmAndS3"
    actions   = ["kms:Decrypt"]
    resources = [aws_kms_key.env.arn]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.region}.amazonaws.com", "s3.${var.region}.amazonaws.com"]
    }
  }
  # DEP-02 recovery-point monitor (lap-recovery-point): read-only describe calls
  # (DescribeSnapshots supports no resource scoping) and metrics in LAP/Backup only.
  statement {
    sid       = "DescribeMediaSnapshots"
    actions   = ["ec2:DescribeSnapshots"]
    resources = ["*"]
  }
  statement {
    sid       = "DescribeOwnDatabaseRestoreWindow"
    actions   = ["rds:DescribeDBInstances", "rds:DescribeDBInstanceAutomatedBackups"]
    resources = [aws_db_instance.this.arn, "arn:aws:rds:${var.region}:${data.aws_caller_identity.current.account_id}:auto-backup:*"]
  }
  statement {
    sid       = "PublishBackupMetrics"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["LAP/Backup"]
    }
  }
  statement {
    sid       = "ReadReleases"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.releases.arn}/releases/*"]
  }
  statement {
    sid       = "ListReleases"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.releases.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["releases/*"]
    }
  }
}

resource "aws_iam_role_policy" "app" {
  name   = "${local.name}-app"
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.app.json
}

resource "aws_iam_instance_profile" "app" {
  name = "${local.name}-app"
  role = aws_iam_role.app.name
}

# --- SES SMTP sender for THIS environment only. Terraform creates the user and
# its policy, never the access key (a key in state would be a secret in state).
# The Owner creates the key once and stores the derived SMTP password in SSM
# (runbook). The policy only allows sending as this environment's From address.
#
# DEP-01: SES sandbox status is per account AND region, so once production is
# granted production access in the same account/region, staging would lose the
# sandbox recipient restriction. Staging therefore carries its own recipient
# allowlist in IAM, independent of the sandbox:
# - Allow only if EVERY recipient (To/Cc/Bcc: ses:Recipients) is on the list
#   (ForAllValues:StringLike) AND the key is present (Null = false; without it
#   ForAllValues is vacuously true for a request without recipients);
# - explicit Deny if ANY recipient is not on the list (mixed sends) or the key
#   is missing - an explicit Deny also wins over any broader policy attached
#   to this user later.
# Entries are exact addresses (no * or ?), see var.mail_recipient_allowlist.
# Semantics: docs.aws.amazon.com/ses/latest/dg/control-user-access.html and the
# IAM guide on multivalued context keys. Real AWS enforcement is UNVERIFIED
# until the first staging send test (runbook section 6).
locals {
  restrict_recipients = var.env != "production"
  ses_send_as_this_environment = {
    Sid       = "SendAsThisEnvironmentOnly"
    Effect    = "Allow"
    Action    = "ses:SendRawEmail"
    Resource  = "*"
    Condition = { StringEquals = { "ses:FromAddress" = var.mail_from_address } }
  }
  ses_smtp_policy_restricted = jsonencode({
    Version = "2012-10-17"
    Statement = [
      merge(local.ses_send_as_this_environment, {
        Condition = {
          StringEquals              = { "ses:FromAddress" = var.mail_from_address }
          "ForAllValues:StringLike" = { "ses:Recipients" = var.mail_recipient_allowlist }
          Null                      = { "ses:Recipients" = "false" }
        }
      }),
      {
        Sid       = "DenyRecipientsOutsideAllowlist"
        Effect    = "Deny"
        Action    = ["ses:SendRawEmail", "ses:SendEmail"]
        Resource  = "*"
        Condition = { "ForAnyValue:StringNotLike" = { "ses:Recipients" = var.mail_recipient_allowlist } }
      },
      {
        Sid       = "DenySendWithoutRecipients"
        Effect    = "Deny"
        Action    = ["ses:SendRawEmail", "ses:SendEmail"]
        Resource  = "*"
        Condition = { Null = { "ses:Recipients" = "true" } }
      },
    ]
  })
  ses_smtp_policy_production = jsonencode({ Version = "2012-10-17", Statement = [local.ses_send_as_this_environment] })
  ses_smtp_policy            = local.restrict_recipients ? local.ses_smtp_policy_restricted : local.ses_smtp_policy_production
}

resource "aws_iam_user" "ses_smtp" {
  name = "${local.name}-ses-smtp"
  path = "/lap/"
}

resource "aws_iam_user_policy" "ses_smtp" {
  name   = "${local.name}-ses-send"
  user   = aws_iam_user.ses_smtp.name
  policy = local.ses_smtp_policy
}

# --- DLM service role for media snapshots.
data "aws_iam_policy_document" "dlm_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["dlm.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "dlm" {
  name               = "${local.name}-dlm"
  assume_role_policy = data.aws_iam_policy_document.dlm_assume.json
}

resource "aws_iam_role_policy_attachment" "dlm" {
  role       = aws_iam_role.dlm.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole"
}
