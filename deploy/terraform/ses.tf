# Environment-specific sending identity (Easy DKIM). A new AWS account's SES is
# in the sandbox per region; staging stays there (verified recipients only,
# 200 messages/24 h). Production access is a separate Owner request.
resource "aws_sesv2_email_identity" "mail" {
  email_identity = var.mail_domain
  dkim_signing_attributes {
    next_signing_key_length = "RSA_2048_BIT"
  }
}
