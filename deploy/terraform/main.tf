locals {
  name = "lap-${var.env}"
  tags = {
    Project   = "language-ai"
    Env       = var.env
    ManagedBy = "terraform"
  }
  ubuntu_ami_parameter = "/aws/service/canonical/ubuntu/server/24.04/stable/current/${var.cpu_architecture == "arm64" ? "arm64" : "amd64"}/hvm/ebs-gp3/ami-id"
  db_port              = 5432
}

data "aws_caller_identity" "current" {}

data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_ssm_parameter" "ubuntu_ami" {
  name = local.ubuntu_ami_parameter
}
