# Production requires a separate Owner approval (G-DEPLOYMENT). Not applied in Phase 9.
env                        = "production"
app_hostname               = "app.example.com"
mail_domain                = "mail.example.com"
mail_from_address          = "no-reply@mail.example.com"
cpu_architecture           = "arm64"
instance_type              = "t4g.medium"
db_instance_class          = "db.t4g.small"
db_backup_retention_days   = 35
db_deletion_protection     = true
enable_cross_region_backup = true
media_volume_gib           = 50
monthly_budget_usd         = 110
alert_email                = "owner@example.com"
route53_zone_id            = ""
