output "url" {
  value = "https://${aws_cloudfront_distribution.main.domain_name}"
}

output "bucket_name" {
  value = aws_s3_bucket.this["website"].id
}

output "distribution_id" {
  value = aws_cloudfront_distribution.main.id
}
