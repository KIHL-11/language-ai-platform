variable "env" {
  description = "Environment name. Each environment is a separate apply with its own tfvars and state."
  type        = string
  validation {
    condition     = contains(["staging", "production"], var.env)
    error_message = "env must be staging or production."
  }
}

variable "region" {
  description = "Primary region (Owner decision: AWS Frankfurt)."
  type        = string
  default     = "eu-central-1"
}

variable "dr_region" {
  description = "EU region that receives replicated backups and snapshot copies."
  type        = string
  default     = "eu-west-1"
}

variable "app_hostname" {
  description = "Public HTTPS host name of this environment, e.g. staging.example.com. Must be a domain the Owner already controls."
  type        = string
}

variable "route53_zone_id" {
  description = "Existing Route 53 hosted zone for the domain. Empty: DNS records are created by the Owner manually (outputs list them)."
  type        = string
  default     = ""
}

variable "mail_domain" {
  description = "Sending domain for this environment only, e.g. staging-mail.example.com (never shared between environments)."
  type        = string
}

variable "mail_from_address" {
  description = "The only From address the environment's SMTP user may send as, e.g. no-reply@staging-mail.example.com."
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9._+-]+@[a-z0-9.-]+$", var.mail_from_address))
    error_message = "mail_from_address must be a plain lowercase address."
  }
}

variable "mail_recipient_allowlist" {
  description = "DEP-01. Staging: the ONLY recipient addresses the staging SMTP user may send to (exact lowercase addresses of verified test inboxes; required, never empty). Production: must be empty (learners sign in with any address)."
  type        = list(string)
  default     = []
  nullable    = false # null falls back to [] and is then refused for staging
  validation {
    condition     = var.env == "production" ? length(var.mail_recipient_allowlist) == 0 : length(var.mail_recipient_allowlist) > 0
    error_message = "mail_recipient_allowlist is required (non-empty) for staging and must be empty for production."
  }
  validation {
    # Exact addresses only: StringLike treats * and ? as wildcards.
    condition     = alltrue([for a in var.mail_recipient_allowlist : can(regex("^[a-z0-9._+-]+@[a-z0-9-]+(\\.[a-z0-9-]+)+$", a))])
    error_message = "mail_recipient_allowlist entries must be exact lowercase addresses (no wildcards)."
  }
  validation {
    condition     = length(distinct(var.mail_recipient_allowlist)) == length(var.mail_recipient_allowlist)
    error_message = "mail_recipient_allowlist must not contain duplicates."
  }
}

variable "cpu_architecture" {
  description = "arm64 (Graviton, default) or x86_64 (fallback if an ARM64 dependency check fails)."
  type        = string
  default     = "arm64"
  validation {
    condition     = contains(["arm64", "x86_64"], var.cpu_architecture)
    error_message = "cpu_architecture must be arm64 or x86_64."
  }
}

variable "instance_type" {
  description = "EC2 type. Must match cpu_architecture: t4g.* for arm64, t3.* for x86_64. 4 GiB is the measured minimum."
  type        = string
  default     = "t4g.medium"
}

variable "root_volume_gib" {
  type    = number
  default = 30
}

variable "media_volume_gib" {
  type    = number
  default = 20
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_allocated_storage_gib" {
  type    = number
  default = 20
}

variable "db_max_allocated_storage_gib" {
  description = "Storage autoscaling ceiling."
  type        = number
  default     = 100
}

variable "db_backup_retention_days" {
  description = "Automated backup / PITR window (Owner requirement: 35, the RDS maximum)."
  type        = number
  default     = 35
  validation {
    condition     = var.db_backup_retention_days >= 1 && var.db_backup_retention_days <= 35
    error_message = "RDS allows 1-35 days."
  }
}

variable "db_deletion_protection" {
  type    = bool
  default = true
}

variable "enable_cross_region_backup" {
  description = "Replicate RDS automated backups and copy daily media snapshots to dr_region."
  type        = bool
  default     = false
}

variable "media_snapshot_retain_hours" {
  description = "How long the half-hourly media snapshots are kept (two hourly schedules offset by 30 minutes)."
  type        = number
  default     = 48
}

variable "media_daily_snapshot_retain_days" {
  type    = number
  default = 35
}

variable "monthly_budget_usd" {
  type = number
}

variable "alert_email" {
  description = "Owner address for budget and alarm notifications (SNS subscriptions must be confirmed by the Owner)."
  type        = string
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}
