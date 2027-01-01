output "app_public_ip" {
  value = aws_eip.app.public_ip
}

output "app_instance_id" {
  value = aws_instance.app.id
}

output "rds_endpoint" {
  description = "Private endpoint; reachable only from the app security group."
  value       = aws_db_instance.this.address
}

output "rds_master_secret_arn" {
  description = "Secrets Manager secret holding the RDS master password (operators only)."
  value       = aws_db_instance.this.master_user_secret[0].secret_arn
}

output "media_volume_id" {
  value = aws_ebs_volume.media.id
}

output "release_bucket" {
  value = aws_s3_bucket.releases.bucket
}

output "kms_key_arn" {
  value = aws_kms_key.env.arn
}

output "ses_smtp_iam_user" {
  description = "Create its access key manually and store the derived SMTP password in SSM (runbook)."
  value       = aws_iam_user.ses_smtp.name
}

output "dns_records_to_create" {
  description = "Only needed when route53_zone_id is empty."
  value = {
    app   = { name = var.app_hostname, type = "A", value = aws_eip.app.public_ip }
    dkim  = [for t in aws_sesv2_email_identity.mail.dkim_signing_attributes[0].tokens : { name = "${t}._domainkey.${var.mail_domain}", type = "CNAME", value = "${t}.dkim.amazonses.com" }]
    dmarc = { name = "_dmarc.${var.mail_domain}", type = "TXT", value = "v=DMARC1; p=quarantine; adkim=s; aspf=r" }
  }
}
