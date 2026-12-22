"""Files that browsers send straight to S3, with a link from the API. Each waits in its bucket's temporary/ folder, which
S3 empties after a day, until the API accepts it."""

from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

MAX_BYTES = 25 * 1024 * 1024
LINK_SECONDS = 10 * 60


class UploadNotFound(Exception):
    """The file was never uploaded, or has already been added or thrown away."""


def create_link(bucket: str, user_id: str, upload_id: UUID) -> dict:
    """An address and form fields that let the browser send one PDF."""
    return s3().generate_presigned_post(
        bucket,
        _key(user_id, upload_id),
        Fields={"Content-Type": "application/pdf"},
        Conditions=[{"Content-Type": "application/pdf"}, ["content-length-range", 1, MAX_BYTES]],
        ExpiresIn=LINK_SECONDS,
    )


def read(bucket: str, user_id: str, upload_id: UUID) -> bytes:
    try:
        return s3().get_object(Bucket=bucket, Key=_key(user_id, upload_id))["Body"].read()
    except ClientError as error:
        if error.response["Error"]["Code"] == "NoSuchKey":
            raise UploadNotFound from error
        raise


def delete(bucket: str, user_id: str, upload_id: UUID) -> None:
    s3().delete_object(Bucket=bucket, Key=_key(user_id, upload_id))


def s3():
    return boto3.client("s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))


def _key(user_id: str, upload_id: UUID) -> str:
    # The user is part of the key, so nobody can add someone else's upload
    return f"temporary/{user_id}/{upload_id}.pdf"
