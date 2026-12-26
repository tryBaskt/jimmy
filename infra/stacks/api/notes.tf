# The Word files users write in Jimmy. Browsers send and fetch them directly, with links from the API.

resource "aws_s3_bucket" "notes" {
  bucket = "jimmy-${var.environment}-notes"
}

resource "aws_s3_bucket_public_access_block" "notes" {
  bucket                  = aws_s3_bucket.notes.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_cors_configuration" "notes" {
  bucket = aws_s3_bucket.notes.id

  cors_rule {
    allowed_origins = [data.terraform_remote_state.stack["frontend"].outputs.url]
    allowed_methods = ["GET", "POST"]
    allowed_headers = ["*"]
    max_age_seconds = 3600
  }
}

# Each save replaces the file, so keep the earlier ones for a while in case something goes wrong
resource "aws_s3_bucket_versioning" "notes" {
  bucket = aws_s3_bucket.notes.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_lifecycle_configuration" "notes" {
  bucket     = aws_s3_bucket.notes.id
  depends_on = [aws_s3_bucket_versioning.notes]

  rule {
    id     = "delete-earlier-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration { noncurrent_days = 7 }
  }
}

data "aws_iam_policy_document" "notes" {
  statement {
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.notes.arn}/*"]
  }

  # Sends messages to open pages. The gateway stack makes the WebSocket API after this one, so its ID isn't known here.
  statement {
    actions   = ["execute-api:ManageConnections"]
    resources = ["arn:aws:execute-api:${var.region}:${local.account_id}:*/live/POST/@connections/*"]
  }
}
