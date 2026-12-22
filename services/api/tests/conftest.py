import os

import boto3
import psycopg
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws


@pytest.fixture(scope="session", autouse=True)
def database(tmp_path_factory):
    """Uses the Postgres in PGHOST if there is one (GitHub Actions), and otherwise starts a small one."""
    if "PGHOST" in os.environ:
        yield
        return
    import pixeltable_pgserver

    server = pixeltable_pgserver.get_server(tmp_path_factory.mktemp("db"))
    os.environ |= {
        "PGHOST": server.get_uri().split("host=")[1],
        "PGUSER": "postgres",
        "PGDATABASE": "postgres",
    }
    yield
    server.cleanup()


@pytest.fixture
def client(monkeypatch):
    for name, value in {
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
    }.items():
        monkeypatch.setenv(name, value)
    with psycopg.connect() as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    with mock_aws():
        monkeypatch.setenv("KMS_KEY_ID", boto3.client("kms").create_key()["KeyMetadata"]["KeyId"])
        from api.main import app

        with TestClient(app, headers={"x-user-id": "ana"}) as test_client:
            yield test_client
