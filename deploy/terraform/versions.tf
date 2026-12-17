terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.80.0, < 7.0.0"
    }
  }
  # State: local by default for review. Before the first apply the Owner creates an
  # encrypted, versioned S3 bucket for state and adds a backend block (see
  # docs/DEPLOYMENT-AWS-STAGING-RUNBOOK.md, step 0). Never commit state files.
}

provider "aws" {
  region = var.region
  default_tags {
    tags = local.tags
  }
}

# Disaster-recovery region for cross-region RDS backup replication and media
# snapshot copies (production only; see var.enable_cross_region_backup).
provider "aws" {
  alias  = "dr"
  region = var.dr_region
  default_tags {
    tags = local.tags
  }
}
