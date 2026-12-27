"""The Word files in S3, one for each note. Browsers send and fetch them directly, with links from the API."""

import os
from uuid import UUID

from api import uploads

WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def key_for(user_id: str, note_id: UUID) -> str:
    return f"notes/{user_id}/{note_id}.docx"


def create_save_link(key: str) -> dict:
    """An address and form fields that let the browser replace the file."""
    return uploads.s3().generate_presigned_post(
        _bucket(),
        key,
        Fields={"Content-Type": WORD},
        Conditions=[{"Content-Type": WORD}, ["content-length-range", 1, uploads.MAX_BYTES]],
        ExpiresIn=uploads.LINK_SECONDS,
    )


def create_open_link(key: str) -> str:
    return uploads.s3().generate_presigned_url(
        "get_object", Params={"Bucket": _bucket(), "Key": key}, ExpiresIn=uploads.LINK_SECONDS
    )


def read(key: str) -> bytes:
    return uploads.s3().get_object(Bucket=_bucket(), Key=key)["Body"].read()


def _bucket() -> str:
    return os.environ["NOTES_BUCKET"]
