# The research papers users upload. Browsers send each file straight to temporary/, with a link from the API, and the API
# moves the ones it accepts to papers/.

resource "aws_s3_bucket" "research_papers" {
  bucket = "jimmy-${var.environment}-research-papers"
}

resource "aws_s3_bucket_public_access_block" "research_papers" {
  bucket                  = aws_s3_bucket.research_papers.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_cors_configuration" "research_papers" {
  bucket = aws_s3_bucket.research_papers.id

  cors_rule {
    allowed_origins = [data.terraform_remote_state.stack["frontend"].outputs.url]
    allowed_methods = ["POST"]
    allowed_headers = ["*"]
    max_age_seconds = 3600
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "research_papers" {
  bucket = aws_s3_bucket.research_papers.id

  rule {
    id     = "delete-abandoned-uploads"
    status = "Enabled"
    filter { prefix = "temporary/" }
    expiration { days = 1 }
  }
}

data "aws_iam_policy_document" "research_papers" {
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.research_papers.arn}/*"]
  }

  # Without this, S3 says "not allowed" instead of "not found" for a missing file
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.research_papers.arn]
  }
}
