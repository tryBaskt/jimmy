"""Run the API on this computer, with no Docker: a small Postgres in .local-db/ and a stand-in for KMS.

Only checking a new watchlist idea uses AWS, for Kimi K3 on Bedrock. Set AWS_PROFILE for that.
"""

import os
from pathlib import Path

import boto3
import pixeltable_pgserver
import uvicorn
from moto import mock_aws
from moto.core import DEFAULT_ACCOUNT_ID
from moto.kms.models import kms_backends

if __name__ == "__main__":
    os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
    if "AWS_PROFILE" not in os.environ:
        os.environ |= {"AWS_ACCESS_KEY_ID": "local", "AWS_SECRET_ACCESS_KEY": "local"}
    database = pixeltable_pgserver.get_server(Path(__file__).parent / ".local-db")
    info = database.get_uri()
    with mock_aws(config={"core": {"mock_credentials": False, "passthrough": {"urls": ["https://bedrock-runtime"]}}}):
        # The same encryption key every run, so API keys saved in an earlier run still work
        kms_id = "00000000-0000-0000-0000-000000000000"
        kms_keys = kms_backends[DEFAULT_ACCOUNT_ID]["us-east-1"].keys
        kms_key = kms_keys.pop(boto3.client("kms").create_key()["KeyMetadata"]["KeyId"])
        kms_key.id, kms_key.key_material = kms_id, bytes(32)
        kms_keys[kms_id] = kms_key
        os.environ["KMS_KEY_ID"] = kms_id
        os.environ |= {"PGHOST": info.split("host=")[1], "PGUSER": "postgres", "PGDATABASE": "postgres"}
        uvicorn.run("api.main:app", port=8000)
