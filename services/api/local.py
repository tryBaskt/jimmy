"""Run the API on this computer, with no Docker and no AWS: a small Postgres in .local-db/ and a stand-in for KMS.

The stand-in makes a new encryption key each run, so keys saved in an earlier run still show but can't be decrypted.
"""

import os
from pathlib import Path

import boto3
import pixeltable_pgserver
import uvicorn
from moto import mock_aws

if __name__ == "__main__":
    os.environ |= {"AWS_DEFAULT_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "local", "AWS_SECRET_ACCESS_KEY": "local"}
    database = pixeltable_pgserver.get_server(Path(__file__).parent / ".local-db")
    info = database.get_uri()
    with mock_aws():
        os.environ["KMS_KEY_ID"] = boto3.client("kms").create_key()["KeyMetadata"]["KeyId"]
        os.environ |= {"PGHOST": info.split("host=")[1], "PGUSER": "postgres", "PGDATABASE": "postgres"}
        uvicorn.run("api.main:app", port=8000)
