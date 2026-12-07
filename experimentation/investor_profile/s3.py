"""Local stand-in for S3: objects are files under local_s3/<bucket>/<key>.

    from s3 import put_file, get_object
    url = put_file("path/to/file.csv")   # -> "s3://documents/<uuid>/file.csv"
    data = get_object(url)               # -> bytes
"""

import shutil
import uuid
from pathlib import Path

ROOT = Path(__file__).parent / "local_s3"
BUCKET = "documents"


def _local_path(url: str) -> Path:
    bucket, key = url.removeprefix("s3://").split("/", 1)
    return ROOT / bucket / key


def put_file(path: str, bucket: str = BUCKET) -> str:
    """Copy a local file into the bucket under a new key; returns its s3:// URL."""
    url = f"s3://{bucket}/{uuid.uuid4()}/{Path(path).name}"
    target = _local_path(url)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
    return url


def get_object(url: str) -> bytes:
    return _local_path(url).read_bytes()
