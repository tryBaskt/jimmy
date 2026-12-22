"""The statements users upload, in S3."""

import os
from uuid import UUID

from api import uploads

LINK_SECONDS = 60 * 60


def create_upload_link(user_id: str, upload_id: UUID) -> dict:
    return uploads.create_link(_bucket(), user_id, upload_id)


def read_upload(user_id: str, upload_id: UUID) -> bytes:
    return uploads.read(_bucket(), user_id, upload_id)


def delete_upload(user_id: str, upload_id: UUID) -> None:
    uploads.delete(_bucket(), user_id, upload_id)


def save_report(portfolio_id: UUID, file_hash: str, file: bytes) -> str:
    """Returns the key the report is saved under. The same file in the same portfolio always gets the same key."""
    key = f"reports/{portfolio_id}/{file_hash}.pdf"
    uploads.s3().put_object(Bucket=_bucket(), Key=key, Body=file, ContentType="application/pdf")
    return key


def read_report(key: str) -> bytes:
    return uploads.s3().get_object(Bucket=_bucket(), Key=key)["Body"].read()


def link_to(key: str) -> str:
    """An address that opens the report in the browser, for an hour."""
    return uploads.s3().generate_presigned_url(
        "get_object", Params={"Bucket": _bucket(), "Key": key}, ExpiresIn=LINK_SECONDS
    )


def _bucket() -> str:
    return os.environ["PORTFOLIO_REPORTS_BUCKET"]
