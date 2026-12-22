"""Research papers in S3. Each saved paper is two files in papers/: the PDF, and its text, so it's only read out of the PDF
once."""

import json
import os
from uuid import UUID, uuid4

from api import uploads
from api.uploads import UploadNotFound

__all__ = ["UploadNotFound"]


def create_upload_link(user_id: str, upload_id: UUID) -> dict:
    return uploads.create_link(_bucket(), user_id, upload_id)


def read_upload(user_id: str, upload_id: UUID) -> bytes:
    return uploads.read(_bucket(), user_id, upload_id)


def delete_upload(user_id: str, upload_id: UUID) -> None:
    uploads.delete(_bucket(), user_id, upload_id)


def save_paper(user_id: str, file: bytes, pages: list[str]) -> str:
    """Returns the key the paper is saved under."""
    key = f"papers/{user_id}/{uuid4()}.pdf"
    s3 = uploads.s3()
    s3.put_object(Bucket=_bucket(), Key=key, Body=file, ContentType="application/pdf")
    s3.put_object(Bucket=_bucket(), Key=_text_key(key), Body=json.dumps(pages).encode(), ContentType="application/json")
    return key


def read_pdf(key: str) -> bytes:
    return uploads.s3().get_object(Bucket=_bucket(), Key=key)["Body"].read()


def read_pages(key: str) -> list[str]:
    return json.loads(uploads.s3().get_object(Bucket=_bucket(), Key=_text_key(key))["Body"].read())


def delete_paper(key: str) -> None:
    for file in (key, _text_key(key)):
        uploads.s3().delete_object(Bucket=_bucket(), Key=file)


def _bucket() -> str:
    return os.environ["PAPERS_BUCKET"]


def _text_key(key: str) -> str:
    return key.removesuffix(".pdf") + ".json"
