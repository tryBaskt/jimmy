"""Research papers in S3. Uploads wait in temporary/, which S3 empties after a day, until the paper is accepted.

Each saved paper is two files in papers/: the PDF, and its text, so it's only read out of the PDF once.
"""

import json
import os
from uuid import UUID, uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

MAX_BYTES = 25 * 1024 * 1024
LINK_SECONDS = 10 * 60


class UploadNotFound(Exception):
    """The file was never uploaded, or has already been added or thrown away."""


def create_upload_link(user_id: str, upload_id: UUID) -> dict:
    """An address and form fields that let the browser send one PDF straight to S3."""
    return _s3().generate_presigned_post(
        _bucket(),
        _upload_key(user_id, upload_id),
        Fields={"Content-Type": "application/pdf"},
        Conditions=[{"Content-Type": "application/pdf"}, ["content-length-range", 1, MAX_BYTES]],
        ExpiresIn=LINK_SECONDS,
    )


def read_upload(user_id: str, upload_id: UUID) -> bytes:
    try:
        return _s3().get_object(Bucket=_bucket(), Key=_upload_key(user_id, upload_id))["Body"].read()
    except ClientError as error:
        if error.response["Error"]["Code"] == "NoSuchKey":
            raise UploadNotFound from error
        raise


def delete_upload(user_id: str, upload_id: UUID) -> None:
    _s3().delete_object(Bucket=_bucket(), Key=_upload_key(user_id, upload_id))


def save_paper(user_id: str, file: bytes, pages: list[str]) -> str:
    """Returns the key the paper is saved under."""
    key = f"papers/{user_id}/{uuid4()}.pdf"
    _s3().put_object(Bucket=_bucket(), Key=key, Body=file, ContentType="application/pdf")
    _s3().put_object(
        Bucket=_bucket(), Key=_text_key(key), Body=json.dumps(pages).encode(), ContentType="application/json"
    )
    return key


def read_pdf(key: str) -> bytes:
    return _s3().get_object(Bucket=_bucket(), Key=key)["Body"].read()


def read_pages(key: str) -> list[str]:
    return json.loads(_s3().get_object(Bucket=_bucket(), Key=_text_key(key))["Body"].read())


def delete_paper(key: str) -> None:
    for file in (key, _text_key(key)):
        _s3().delete_object(Bucket=_bucket(), Key=file)


def _s3():
    return boto3.client("s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))


def _bucket() -> str:
    return os.environ["PAPERS_BUCKET"]


def _upload_key(user_id: str, upload_id: UUID) -> str:
    # The user is part of the key, so nobody can add someone else's upload
    return f"temporary/{user_id}/{upload_id}.pdf"


def _text_key(key: str) -> str:
    return key.removesuffix(".pdf") + ".json"
