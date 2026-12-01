"""
Configuration from environment variables (set by ECS / Lambda) and API keys from Secrets Manager.

Environment variables:
  AWS_REGION             region for AWS clients
  DOCUMENTS_BUCKET       S3 bucket holding uploaded documents
  DB_HOST, DB_PORT       Aurora endpoint (workers connect over the VPC)
  DB_NAME                database name
  DB_SECRET_ARN          Secrets Manager secret with the database username and password (RDS-managed)
  ANTHROPIC_SECRET_ARN   secret holding the Anthropic API key (plain string)
  BIGDATA_SECRET_ARN     secret holding the Bigdata.com API key (plain string)
  GOOGLE_SECRET_ARN      secret holding the Google OAuth client as JSON {client_id, client_secret}
  TOKEN_KMS_KEY_ARN      KMS key that encrypts stored Gmail refresh tokens
  JIMMY_MODEL_<ROLE>     optional model overrides: EXTRACT, ENRICH, CLASSIFY, PROFILE
"""

import json
import os
from dataclasses import dataclass
from functools import cache

import boto3


@dataclass(frozen=True)
class Settings:
    region: str
    documents_bucket: str
    db_host: str
    db_port: int
    db_name: str
    db_secret_arn: str
    anthropic_secret_arn: str
    bigdata_secret_arn: str
    google_secret_arn: str
    token_kms_key_arn: str
    model_extract: str
    model_enrich: str
    model_classify: str
    model_profile: str


@cache
def get_settings() -> Settings:
    env = os.environ.get
    return Settings(
        region=env("AWS_REGION", "us-east-1"),
        documents_bucket=env("DOCUMENTS_BUCKET", ""),
        db_host=env("DB_HOST", ""),
        db_port=int(env("DB_PORT", "5432")),
        db_name=env("DB_NAME", "jimmy"),
        db_secret_arn=env("DB_SECRET_ARN", ""),
        anthropic_secret_arn=env("ANTHROPIC_SECRET_ARN", ""),
        bigdata_secret_arn=env("BIGDATA_SECRET_ARN", ""),
        google_secret_arn=env("GOOGLE_SECRET_ARN", ""),
        token_kms_key_arn=env("TOKEN_KMS_KEY_ARN", ""),
        model_extract=env("JIMMY_MODEL_EXTRACT", "claude-sonnet-5-5"),
        model_enrich=env("JIMMY_MODEL_ENRICH", "claude-sonnet-5-5"),
        model_classify=env("JIMMY_MODEL_CLASSIFY", "claude-haiku-5-5"),
        model_profile=env("JIMMY_MODEL_PROFILE", "claude-opus-5-5"),
    )


@cache
def get_secret(arn: str) -> str:
    """Secret value as a string, fetched once per process."""
    if not arn:
        raise RuntimeError("Secret ARN is not configured.")
    client = boto3.client("secretsmanager", region_name=get_settings().region)
    return client.get_secret_value(SecretId=arn)["SecretString"]


def get_json_secret(arn: str) -> dict:
    return json.loads(get_secret(arn))
