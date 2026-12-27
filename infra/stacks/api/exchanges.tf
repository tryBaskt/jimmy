# What the AI is asked for each user, and what it answers, one file each. The exchanges table has a record of each.

resource "aws_s3_bucket" "exchanges" {
  bucket = "jimmy-${var.environment}-exchanges"
}

resource "aws_s3_bucket_public_access_block" "exchanges" {
  bucket                  = aws_s3_bucket.exchanges.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "exchanges" {
  statement {
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.exchanges.arn}/*"]
  }
}
