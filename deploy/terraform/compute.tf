resource "aws_instance" "app" {
  ami                         = data.aws_ssm_parameter.ubuntu_ami.value
  instance_type               = var.instance_type
  subnet_id                   = aws_subnet.public_a.id
  vpc_security_group_ids      = [aws_security_group.app.id]
  iam_instance_profile        = aws_iam_instance_profile.app.name
  associate_public_ip_address = false # the Elastic IP below is the public address
  disable_api_termination     = var.env == "production"
  monitoring                  = false
  ebs_optimized               = true

  metadata_options {
    http_tokens                 = "required" # IMDSv2 only
    http_put_response_hop_limit = 1
    http_endpoint               = "enabled"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.root_volume_gib
    encrypted             = true
    kms_key_id            = aws_kms_key.env.arn
    delete_on_termination = true # the root volume is rebuildable; data lives on RDS and the media volume
  }

  user_data = templatefile("${path.module}/templates/cloud-init.yaml.tftpl", {
    env            = var.env
    region         = var.region
    app_hostname   = var.app_hostname
    media_volume   = replace(aws_ebs_volume.media.id, "-", "")
    release_bucket = aws_s3_bucket.releases.bucket
    # Same script as deploy/host/bin/lap-prepare-media (tested by
    # deploy/scripts/test-media-volume.sh); inserted verbatim, not templated.
    prepare_media = file("${path.module}/../host/bin/lap-prepare-media")
  })
  user_data_replace_on_change = false

  lifecycle {
    ignore_changes = [ami] # AMI updates are deliberate instance replacements, not drift
  }

  tags = { Name = "${local.name}-app" }
}

resource "aws_eip" "app" {
  domain   = "vpc"
  instance = aws_instance.app.id
  tags     = { Name = "${local.name}-app" }
}

# Media lives on its own encrypted volume (CLOUD_MEDIA_ROOT=/srv/media), never
# on the root volume, and is protected by the DLM snapshot policy in backup.tf.
resource "aws_ebs_volume" "media" {
  availability_zone = aws_subnet.public_a.availability_zone
  type              = "gp3"
  size              = var.media_volume_gib
  encrypted         = true
  kms_key_id        = aws_kms_key.env.arn
  tags = {
    Name          = "${local.name}-media"
    SnapshotGroup = "${local.name}-media"
  }
  lifecycle {
    prevent_destroy = false # set true for production after the first apply (runbook)
  }
}

resource "aws_volume_attachment" "media" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.media.id
  instance_id = aws_instance.app.id
}

# Release artifacts (built by deploy/scripts/build-release.sh in CI) - private,
# versioned, KMS-encrypted.
resource "aws_s3_bucket" "releases" {
  bucket_prefix = "${local.name}-releases-"
}

resource "aws_s3_bucket_versioning" "releases" {
  bucket = aws_s3_bucket.releases.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "releases" {
  bucket = aws_s3_bucket.releases.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.env.arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "releases" {
  bucket                  = aws_s3_bucket.releases.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "releases" {
  bucket = aws_s3_bucket.releases.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}
