# The monthly statements users upload, and the portfolio profiles they lead to. Browsers send each file straight to
# temporary/, with a link from the API, and the API moves the ones it can read to reports/.

resource "aws_s3_bucket" "portfolio_reports" {
  bucket = "jimmy-${var.environment}-portfolio-reports"
}

resource "aws_s3_bucket_public_access_block" "portfolio_reports" {
  bucket                  = aws_s3_bucket.portfolio_reports.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_cors_configuration" "portfolio_reports" {
  bucket = aws_s3_bucket.portfolio_reports.id

  cors_rule {
    allowed_origins = [data.terraform_remote_state.stack["frontend"].outputs.url]
    allowed_methods = ["POST"]
    allowed_headers = ["*"]
    max_age_seconds = 3600
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "portfolio_reports" {
  bucket = aws_s3_bucket.portfolio_reports.id

  rule {
    id     = "delete-abandoned-uploads"
    status = "Enabled"
    filter { prefix = "temporary/" }
    expiration { days = 1 }
  }
}

resource "aws_dynamodb_table" "portfolio_profiles" {
  name         = "${local.name}-portfolio-profiles"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "portfolio_id"
  range_key    = "created_at"

  attribute {
    name = "portfolio_id"
    type = "S"
  }

  attribute {
    name = "created_at"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }
}

data "aws_iam_policy_document" "portfolios" {
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.portfolio_reports.arn}/*"]
  }

  # Without this, S3 says "not allowed" instead of "not found" for a missing file
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.portfolio_reports.arn]
  }

  statement {
    actions   = ["dynamodb:PutItem", "dynamodb:Query"]
    resources = [aws_dynamodb_table.portfolio_profiles.arn]
  }
}
