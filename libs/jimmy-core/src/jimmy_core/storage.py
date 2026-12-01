"""Uploaded documents in S3."""

from functools import cache

import boto3

from .settings import get_settings


@cache
def _s3():
    return boto3.client("s3", region_name=get_settings().region)


def get_document(key: str) -> bytes:
    return _s3().get_object(Bucket=get_settings().documents_bucket, Key=key)["Body"].read()


def put_object(key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    _s3().put_object(Bucket=get_settings().documents_bucket, Key=key, Body=data, ContentType=content_type)
