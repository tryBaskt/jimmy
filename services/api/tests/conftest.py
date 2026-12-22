import json
import os

import boto3
import httpx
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


@pytest.fixture(autouse=True)
def kimi(monkeypatch):
    """Stands in for Kimi K3 on Bedrock. Set `answer` to what it says, or to an error."""

    class Kimi:
        def __init__(self):
            self.answer = {"valid": True, "reason": "", "name": "Luxury slowdown"}
            self.calls = []

        def converse(self, **request):
            self.calls.append(request)
            if isinstance(self.answer, Exception):
                raise self.answer
            text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
            thinking = {"reasoningContent": {"reasoningText": {"text": "Hmm."}}}
            return {"output": {"message": {"content": [thinking, {"text": text}]}}}

    fake = Kimi()
    real_client = boto3.client
    monkeypatch.setattr(
        "api.idea_check.boto3.client",
        lambda name, **options: fake if name == "bedrock-runtime" else real_client(name, **options),
    )
    return fake


@pytest.fixture(autouse=True)
def provider(monkeypatch):
    """Stands in for Anthropic, OpenAI, and Bigdata.com. Set `answer` to a status code or an error,
    or `answers` to give one provider its own. `models` is what each one lists."""

    class Provider:
        answer = 200

        def get(self, url, headers, timeout):
            self.calls.append((url, headers))
            host = httpx.URL(url).host
            answer = self.answers.get(host, self.answer)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer, json={"data": self.models.get(host, [])})

    fake = Provider()
    fake.calls, fake.answers, fake.models = [], {}, {}
    monkeypatch.setattr("jimmy_common.plugins.httpx.get", fake.get)
    return fake
