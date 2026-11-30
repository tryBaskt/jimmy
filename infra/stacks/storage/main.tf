data "aws_caller_identity" "current" {}

# The web app's URL, so only it can upload from a browser (CORS).
data "terraform_remote_state" "frontend" {
  backend = "s3"
  config = {
    bucket = "jimmy-${var.environment}-state-${data.aws_caller_identity.current.account_id}"
    key    = "frontend/terraform.tfstate"
    region = var.region
  }
}

locals {
  name = "jimmy-${var.environment}"
}

# Uploaded account statements. Objects live under runs/<user>/documents/<document>/<file>.
resource "aws_s3_bucket" "documents" {
  bucket = "${local.name}-investor-profile-runs-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_public_access_block" "documents" {
  bucket                  = aws_s3_bucket.documents.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "documents" {
  bucket = aws_s3_bucket.documents.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "documents" {
  bucket = aws_s3_bucket.documents.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "documents" {
  bucket = aws_s3_bucket.documents.id
  versioning_configuration {
    status = "Enabled"
  }
}

# Browsers upload and download with pre-signed URLs issued by the API.
resource "aws_s3_bucket_cors_configuration" "documents" {
  bucket = aws_s3_bucket.documents.id
  cors_rule {
    allowed_methods = ["PUT", "GET"]
    allowed_origins = [data.terraform_remote_state.frontend.outputs.url]
    allowed_headers = ["content-type"]
    max_age_seconds = 3000
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "documents" {
  bucket = aws_s3_bucket.documents.id
  rule {
    id     = "abort-incomplete-uploads"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}
