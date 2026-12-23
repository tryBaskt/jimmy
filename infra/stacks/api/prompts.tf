# What the models are told. Each change to a prompt is a new version, and the newest is the live one.

resource "aws_dynamodb_table" "prompts" {
  name         = "${local.name}-prompts"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "prompt_id"
  range_key    = "version"

  attribute {
    name = "prompt_id"
    type = "S"
  }

  attribute {
    name = "version"
    type = "N"
  }

  point_in_time_recovery {
    enabled = true
  }
}

data "aws_iam_policy_document" "prompts" {
  statement {
    actions   = ["dynamodb:Query"]
    resources = [aws_dynamodb_table.prompts.arn]
  }
}
