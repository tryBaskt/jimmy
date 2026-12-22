"""The emails a scan fetched, kept in S3 until they're read, so a scan that fails doesn't have to fetch them again.
S3 empties temporary/ after a day."""

import os
from uuid import UUID

import boto3


def save(scan_id: UUID, message_id: str, raw: bytes) -> None:
    boto3.client("s3").put_object(Bucket=_bucket(), Key=_folder(scan_id) + message_id, Body=raw)


def read(scan_id: UUID, message_id: str) -> bytes:
    return boto3.client("s3").get_object(Bucket=_bucket(), Key=_folder(scan_id) + message_id)["Body"].read()


def delete(scan_id: UUID, message_id: str) -> None:
    boto3.client("s3").delete_object(Bucket=_bucket(), Key=_folder(scan_id) + message_id)


def list_ids(scan_id: UUID) -> list[str]:
    pages = boto3.client("s3").get_paginator("list_objects_v2").paginate(Bucket=_bucket(), Prefix=_folder(scan_id))
    return [file["Key"].removeprefix(_folder(scan_id)) for page in pages for file in page.get("Contents", [])]


def _bucket() -> str:
    return os.environ["PAPERS_BUCKET"]


def _folder(scan_id: UUID) -> str:
    return f"temporary/emails/{scan_id}/"
