import base64
import io
import json
import os
import re
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import unquote

import boto3
import httpx
import psycopg
import pytest
from botocore.exceptions import ClientError
from fake_data_api import FakeDataApi
from fastapi.testclient import TestClient
from moto import mock_aws

from api.prompts import store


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
        monkeypatch.setenv("PAPERS_BUCKET", "papers")
        boto3.client("s3").create_bucket(Bucket="papers")
        sqs = boto3.client("sqs")
        monkeypatch.setenv("PORTFOLIO_REPORTS_BUCKET", "reports")
        boto3.client("s3").create_bucket(Bucket="reports")
        monkeypatch.setenv("PORTFOLIO_PROFILES_TABLE", "profiles")
        boto3.client("dynamodb").create_table(
            TableName="profiles",
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[
                {"AttributeName": "portfolio_id", "KeyType": "HASH"},
                {"AttributeName": "created_at", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "portfolio_id", "AttributeType": "S"},
                {"AttributeName": "created_at", "AttributeType": "S"},
            ],
        )
        monkeypatch.setenv("PROMPTS_TABLE", "prompts")
        boto3.client("dynamodb").create_table(
            TableName="prompts",
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[
                {"AttributeName": "prompt_id", "KeyType": "HASH"},
                {"AttributeName": "version", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "prompt_id", "AttributeType": "S"},
                {"AttributeName": "version", "AttributeType": "N"},
            ],
        )
        store._cache.clear()
        store.add_first_versions()
        for name in ("WATCHLIST_CHECKS", "EMAIL_SCANS", "PORTFOLIO_REPORTS"):
            url = sqs.create_queue(QueueName=name)["QueueUrl"]
            arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
            monkeypatch.setenv(f"{name}_QUEUE_URL", url)
            monkeypatch.setenv(f"{name}_QUEUE_ARN", arn)
        boto3.client("scheduler").create_schedule_group(Name="scans")
        monkeypatch.setenv("SCAN_SCHEDULE_GROUP", "scans")
        monkeypatch.setenv("SCAN_SCHEDULE_ROLE_ARN", "arn:aws:iam::123456789012:role/scans")
        for company in ("google", "microsoft"):
            sign_in = json.dumps({"client_id": "jimmy", "client_secret": "made-up"})
            boto3.client("secretsmanager").create_secret(Name=company, SecretString=sign_in)
            monkeypatch.setenv(f"{company.upper()}_SECRET_ID", company)
        monkeypatch.setenv("WEB_URL", "https://jimmy.test")
        from api.main import app

        with TestClient(app, headers={"x-user-id": "ana"}) as test_client:
            yield test_client


@pytest.fixture(autouse=True)
def data_api(monkeypatch):
    """Lambdas use this for the database."""
    fake = FakeDataApi()
    real_client = boto3.client
    monkeypatch.setattr(
        "jimmy_common.data_api.boto3.client",
        lambda name, **options: fake if name == "rds-data" else real_client(name, **options),
    )
    return fake


@pytest.fixture
def run_queue(client, monkeypatch):
    """Runs a Lambda's waiting messages, and the ones they lead to, the way AWS does. Returns how many ran."""

    class Context:
        milliseconds = 900_000

        def get_remaining_time_in_millis(self):
            return self.milliseconds

    def run(handler, queue, only=None):
        sqs, url, ran = boto3.client("sqs"), os.environ[f"{queue}_QUEUE_URL"], 0
        while ran != only:
            found = sqs.receive_message(QueueUrl=url, MessageSystemAttributeNames=["ApproximateReceiveCount"])
            if "Messages" not in found:
                break
            [message] = found["Messages"]
            record = {
                "messageId": message["MessageId"],
                "receiptHandle": message["ReceiptHandle"],
                "body": message["Body"],
                "attributes": message["Attributes"],
            }
            with monkeypatch.context() as patch:
                patch.setenv("DB_CLUSTER_ARN", "arn:cluster")
                patch.setenv("DB_SECRET_ARN", "arn:secret")
                failed = handler({"Records": [record]}, run.context)["batchItemFailures"]
            # Don't make the test wait for the next try
            if failed:
                sqs.change_message_visibility(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"], VisibilityTimeout=0)
            else:
                sqs.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])
            ran += 1
        return ran

    run.context = Context()
    return run


@pytest.fixture
def run_checks(run_queue):
    from api.watchlist_checks import worker

    return lambda only=None: run_queue(worker.handler, "WATCHLIST_CHECKS", only)


@pytest.fixture(autouse=True)
def kimi(monkeypatch):
    """Stands in for Bedrock. Set `answer` to what Kimi K3 says, or to an error. Titan's `vector` is the same for every
    paper unless changed, so they all look alike."""

    class Kimi:
        vector = [1.0] + [0.0] * 1023

        def invoke_model(self, modelId, body):
            if self.vector is None:
                raise ClientError({"Error": {"Code": "ThrottlingException", "Message": ""}}, "InvokeModel")
            return {"body": io.BytesIO(json.dumps({"embedding": self.vector}).encode())}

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
        "boto3.client",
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


@pytest.fixture
def llm(monkeypatch):
    """Stands in for the Claude and GPT models, as a local server that the providers' own libraries talk to.
    Set `answer` to what the model says, or `status` and `error` to make it fail."""

    class Llm:
        def __init__(self):
            self.answer = {
                "explanation": "It forecasts a copper deficit.",
                "match_pct": 92,
                "direction": "SUPPORTS",
                "evidence": [{"quote": "The refined market moves into a deficit in 2027.", "page": 2}],
            }
            self.status, self.error, self.stop = 200, {}, None
            self.calls = []  # (path, headers, body)

        def reply(self, path):
            if self.status != 200:
                return {"type": "error", "error": self.error}
            answer = self.answer(self.calls[-1][2]) if callable(self.answer) else self.answer
            text = answer if isinstance(answer, str) else json.dumps(answer)
            if path == "/v1/messages":
                return {
                    "id": "m",
                    "type": "message",
                    "role": "assistant",
                    "model": "m",
                    "content": [
                        {"type": "thinking", "thinking": "Hmm.", "signature": "s"},
                        {"type": "text", "text": text},
                    ],
                    "stop_reason": self.stop or "end_turn",
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                }
            content = [{"type": "output_text", "text": text, "annotations": []}]
            return {
                "id": "r",
                "object": "response",
                "model": "m",
                "status": self.stop or "completed",
                "output": [
                    {"id": "o", "type": "message", "role": "assistant", "status": "completed", "content": content}
                ],
            }

    fake = Llm()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            fake.calls.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
            answer = json.dumps(fake.reply(self.path)).encode()
            self.send_response(fake.status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("ANTHROPIC_BASE_URL", address)
    monkeypatch.setenv("OPENAI_BASE_URL", f"{address}/v1")
    for plugin in ("anthropic", "openai"):
        monkeypatch.setattr(f"jimmy_common.plugins.{plugin}.RETRIES", 0)
    yield fake
    server.shutdown()
    server.server_close()


@pytest.fixture
def make_pdf():
    """Makes a PDF with the given text on each page."""

    def make(*pages: str) -> bytes:
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Count %d /Kids [%s] >>"
            % (len(pages), b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(len(pages)))),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
        for i, text in enumerate(pages):
            lines = b" ".join(b"(%s) Tj T*" % line.encode() for line in text.split("\n") if line)
            stream = b"BT /F1 12 Tf 14 TL 50 740 Td %s ET" % lines
            objects.append(
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R"
                b" /Resources << /Font << /F1 3 0 R >> >> >>" % (5 + 2 * i)
            )
            objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        file, offsets = b"%PDF-1.4\n", []
        for number, content in enumerate(objects, 1):
            offsets.append(len(file))
            file += b"%d 0 obj\n%s\nendobj\n" % (number, content)
        table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
        size, start = len(objects) + 1, len(file)
        file += b"xref\n0 %d\n0000000000 65535 f \n%s" % (size, table)
        return file + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (size, start)

    return make


@pytest.fixture
def ana(client, provider):
    """A user whose Anthropic key can use one model."""
    client.put("/plugins/anthropic/key", json={"api_key": "sk-ant-made-up-test-key-0000a1b2"})
    provider.models["api.anthropic.com"] = [{"id": "claude-sonnet-5-6", "display_name": "Claude Sonnet 5.6"}]
    return client


@pytest.fixture
def add_idea(ana, kimi):
    def add(name="Copper shortage", **changes):
        kimi.answer = {"valid": True, "reason": "", "name": name}
        body = {"description": f"{name} is coming", "llm_model": "claude-sonnet-5-6", **changes}
        added = ana.post("/watchlist", json=body)
        assert added.status_code == 201
        return added.json()

    return add


@pytest.fixture
def add_paper(ana, kimi, make_pdf):
    """Uploads a paper the way the web app does. `answer` is what Kimi says about it."""

    def add(*pages, name="Copper.pdf", file=None, answer=None, user="ana"):
        headers = {"x-user-id": user}
        upload_id = ana.post("/research-papers/upload-link", headers=headers).json()["upload_id"]
        file = file or make_pdf(*(pages or ("Copper outlook", "The refined market moves into a deficit in 2027.")))
        boto3.client("s3").put_object(Bucket="papers", Key=f"temporary/{user}/{upload_id}.pdf", Body=file)
        kimi.answer = answer or {"is_research": True, "reason": ""}
        return ana.post("/research-papers", json={"upload_id": upload_id, "file_name": name}, headers=headers)

    return add


@pytest.fixture
def providers(monkeypatch):
    """Stands in for the internet for email accounts. The fakes below add themselves, by host."""

    class Providers(dict):
        HTTPError = httpx.HTTPError
        Response = httpx.Response

        def post(self, url, data, timeout):
            return self[httpx.URL(url).host].post(url, data)

        def get(self, url, params, headers, timeout):
            return self[httpx.URL(url).host].get(url, params, headers)

    fake = Providers()
    fake.waits = []
    monkeypatch.setattr("api.email_accounts.shared.httpx", fake)
    monkeypatch.setattr("api.email_accounts.shared.time.sleep", fake.waits.append)
    return fake


@pytest.fixture
def google(providers):
    """Stands in for Google's sign-in and Gmail. `emails` holds what's in the mailbox: when each came, and its content."""

    class Google:
        def __init__(self):
            self.address, self.scope = "ana@example.com", "https://www.googleapis.com/auth/gmail.readonly"
            self.token_answer = None  # a (status, body) to answer instead of tokens
            self.emails, self.reads, self.fail_reads = {}, [], 0

        def post(self, url, data):
            assert (url, data["client_id"], data["client_secret"]) == (
                "https://oauth2.googleapis.com/token",
                "jimmy",
                "made-up",
            )
            if self.token_answer:
                status, body = self.token_answer
                return httpx.Response(status, json=body)
            tokens = {"access_token": "access", "scope": self.scope}
            if data["grant_type"] == "authorization_code":
                assert (data["code"], data["redirect_uri"]) == ("good", "https://jimmy.test/plug-ins")
                tokens["refresh_token"] = f"refresh {self.address}"
            else:
                assert data["refresh_token"] == f"refresh {self.address}"
            return httpx.Response(200, json=tokens)

        def get(self, url, params, headers):
            assert headers == {"authorization": "Bearer access"}
            path = url.removeprefix("https://gmail.googleapis.com/gmail/v1/users/me")
            if path == "/profile":
                return httpx.Response(200, json={"emailAddress": self.address})
            if path == "/messages":
                # Two pages, to check that both are read
                ids, start = list(self.emails), int(params.get("pageToken", 0))
                more = {"nextPageToken": str(start + 2)} if start + 2 < len(ids) else {}
                return httpx.Response(200, json={"messages": [{"id": id} for id in ids[start : start + 2]], **more})
            id = path.removeprefix("/messages/")
            self.reads.append(id)
            if self.fail_reads:
                self.fail_reads -= 1
                return httpx.Response(500)
            received_at, raw = self.emails[id]
            milliseconds = str(int(received_at.timestamp() * 1000))
            encoded = base64.urlsafe_b64encode(raw).decode().rstrip("=")
            return httpx.Response(200, json={"internalDate": milliseconds, "raw": encoded})

    fake = Google()
    providers |= {"oauth2.googleapis.com": fake, "gmail.googleapis.com": fake}
    return fake


@pytest.fixture
def microsoft(providers):
    """Stands in for Microsoft's sign-in and Graph. `emails` is like Google's, and `folders` says where the ones that
    aren't in the inbox are."""

    class Microsoft:
        def __init__(self):
            self.address = "ana@example.com"
            self.scope = "https://graph.microsoft.com/Mail.Read https://graph.microsoft.com/User.Read"
            self.profile = None  # to answer instead of the address
            self.token_answer = None
            self.refresh_token, self.refreshes = "", 0
            self.emails, self.folders, self.reads = {}, {}, []
            self.read_answers = []  # to answer instead of an email

        def post(self, url, data):
            assert (url, data["client_id"], data["client_secret"], data["scope"]) == (
                "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                "jimmy",
                "made-up",
                "offline_access User.Read Mail.Read",
            )
            if self.token_answer:
                status, body = self.token_answer
                return httpx.Response(status, json=body)
            if data["grant_type"] == "authorization_code":
                assert (data["code"], data["redirect_uri"]) == ("good", "https://jimmy.test/plug-ins")
            else:
                # Stricter than Microsoft, which still takes the old one for a while
                assert data["refresh_token"] == self.refresh_token
            self.refreshes += 1
            self.refresh_token = f"refresh {self.refreshes}"
            tokens = {"access_token": "access", "scope": self.scope, "refresh_token": self.refresh_token}
            return httpx.Response(200, json=tokens)

        def get(self, url, params, headers):
            assert headers["authorization"] == "Bearer access"
            url = httpx.URL(url)
            path = url.raw_path.decode().partition("?")[0].removeprefix("/v1.0/me")
            if not path:
                profile = self.profile or {"mail": self.address, "userPrincipalName": "ana@example.onmicrosoft.com"}
                return httpx.Response(200, json=profile)
            assert headers["prefer"] == 'IdType="ImmutableId"'
            if path.startswith("/mailFolders/"):
                return httpx.Response(200, json={"id": path.removeprefix("/mailFolders/")})
            if path == "/messages":
                return httpx.Response(200, json=self.list(url, params))
            id = unquote(path.removeprefix("/messages/").removesuffix("/$value"))
            self.reads.append(id)
            if self.read_answers:
                return self.read_answers.pop(0)
            return httpx.Response(200, content=self.emails[id][1]) if id in self.emails else httpx.Response(404)

        def list(self, url, params):
            """Two pages, like Google's. The link to the second already has the search in it."""
            start = int(url.params.get("$skip", 0))
            assert (params is None) == bool(start)
            search = params["$filter"] if params else url.params["$filter"]
            first, last = re.fullmatch(r"receivedDateTime ge (\S+Z) and receivedDateTime lt (\S+Z)", search).groups()
            found = [
                {
                    "id": id,
                    "receivedDateTime": received_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "isDraft": self.folders.get(id) == "drafts",
                    "parentFolderId": self.folders.get(id, "inbox"),
                }
                for id, (received_at, _) in self.emails.items()
                if datetime.fromisoformat(first) <= received_at < datetime.fromisoformat(last)
            ]
            next_page = httpx.URL(url, params={"$filter": search, "$skip": start + 2})
            more = {"@odata.nextLink": str(next_page)} if start + 2 < len(found) else {}
            return {"value": found[start : start + 2], **more}

    fake = Microsoft()
    providers |= {"login.microsoftonline.com": fake, "graph.microsoft.com": fake}
    return fake


@pytest.fixture
def connect(client, request):
    """Connects an email account the way the web app does."""

    def connect(address="ana@example.com", user="ana", provider="GMAIL"):
        headers = {"x-user-id": user}
        request.getfixturevalue({"GMAIL": "google", "OUTLOOK": "microsoft"}[provider]).address = address
        url = client.post("/email-accounts/sign-in-link", json={"provider": provider}, headers=headers).json()["url"]
        state = httpx.URL(url).params["state"]
        return client.post("/email-accounts", json={"code": "good", "state": state}, headers=headers)

    return connect
