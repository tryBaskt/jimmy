import base64
import io
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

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
        monkeypatch.setenv("EXCHANGES_BUCKET", "exchanges")
        boto3.client("s3").create_bucket(Bucket="exchanges")
        monkeypatch.setenv("NOTES_BUCKET", "notes")
        boto3.client("s3").create_bucket(Bucket="notes")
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
        monkeypatch.setenv("USER_PROFILES_TABLE", "user-profiles")
        boto3.client("dynamodb").create_table(
            TableName="user-profiles",
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": "S"}],
        )
        store._cache.clear()
        store.add_first_versions()
        for name in ("WATCHLIST_CHECKS", "EMAIL_SCANS", "PORTFOLIO_REPORTS", "SEARCH_ITEMS", "USER_REVIEWS"):
            url = sqs.create_queue(QueueName=name)["QueueUrl"]
            arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
            monkeypatch.setenv(f"{name}_QUEUE_URL", url)
            monkeypatch.setenv(f"{name}_QUEUE_ARN", arn)
        fifo = {"FifoQueue": "true", "ContentBasedDeduplication": "true"}
        url = sqs.create_queue(QueueName="JIMMY_REQUESTS.fifo", Attributes=fifo)["QueueUrl"]
        monkeypatch.setenv("JIMMY_REQUESTS_QUEUE_URL", url)
        boto3.client("scheduler").create_schedule_group(Name="scans")
        monkeypatch.setenv("SCAN_SCHEDULE_GROUP", "scans")
        monkeypatch.setenv("SCAN_SCHEDULE_ROLE_ARN", "arn:aws:iam::123456789012:role/scans")
        google = json.dumps({"client_id": "jimmy", "client_secret": "made-up"})
        boto3.client("secretsmanager").create_secret(Name="google", SecretString=google)
        monkeypatch.setenv("GOOGLE_SECRET_ID", "google")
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
    """Stands in for Anthropic, OpenAI, Bigdata.com, and Finnhub. Set `answer` to a status code or an error,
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


def stream_events(reply):
    """A whole answer from either provider, as the events it's streamed in. Text comes in pieces of 5 characters."""

    def pieces(text):
        return [text[i : i + 5] for i in range(0, len(text), 5)]

    if reply.get("object") == "response":
        for number, item in enumerate(reply["output"]):
            place = {"item_id": item["id"], "output_index": number, "sequence_number": 0}
            for part in item.get("summary", []):
                empty = {"type": "summary_text", "text": ""}
                yield {"type": "response.reasoning_summary_part.added", "summary_index": 0, "part": empty} | place
                for piece in pieces(part["text"]):
                    delta = {"type": "response.reasoning_summary_text.delta", "summary_index": 0, "delta": piece}
                    yield delta | place
            for part in item.get("content", []):
                for piece in pieces(part["text"]):
                    delta = {"type": "response.output_text.delta", "content_index": 0, "delta": piece, "logprobs": []}
                    yield delta | place
        yield {"type": f"response.{reply['status']}", "sequence_number": 0, "response": reply}
        return
    yield {"type": "message_start", "message": reply | {"content": [], "stop_reason": None}}
    for number, block in enumerate(reply["content"]):
        kind, empty = block["type"], {"thinking": "", "signature": "", "text": "", "input": {}}
        start = {name: empty.get(name, value) for name, value in block.items()}
        yield {"type": "content_block_start", "index": number, "content_block": start}
        if kind == "tool_use":
            deltas = [{"type": "input_json_delta", "partial_json": json.dumps(block["input"])}]
        else:
            # Titles of what it's thinking about come whole
            parts = block[kind].splitlines(keepends=True) if kind == "thinking" else pieces(block[kind])
            deltas = [{"type": f"{kind}_delta", kind: part} for part in parts]
        if kind == "thinking":
            deltas.append({"type": "signature_delta", "signature": block["signature"]})
        for delta in deltas:
            yield {"type": "content_block_delta", "index": number, "delta": delta}
        yield {"type": "content_block_stop", "index": number}
    yield {
        "type": "message_delta",
        "delta": {"stop_reason": reply["stop_reason"], "stop_sequence": None},
        "usage": reply["usage"],
    }
    yield {"type": "message_stop"}


@pytest.fixture
def llm(monkeypatch):
    """Stands in for the Claude and GPT models, as a local server that the providers' own libraries talk to.
    Set `answer` to what the model says, or `status` and `error` to make it fail. A list of (tool, arguments) makes it
    use those tools."""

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
            self.pause = 0  # seconds between the parts of a streamed answer
            self.refuse = None  # takes a request, and gives the error for it, or None

        def use_tools(self, path, calls):
            if path == "/v1/messages":
                content = [{"type": "thinking", "thinking": "", "signature": "s"}]
                content += [
                    {"type": "tool_use", "id": f"t{i}", "name": name, "input": arguments}
                    for i, (name, arguments) in enumerate(calls)
                ]
                usage = {"input_tokens": 1, "output_tokens": 1}
                message = {"id": "m", "type": "message", "role": "assistant", "model": "m", "usage": usage}
                return message | {"content": content, "stop_reason": "tool_use"}
            output = [{"type": "reasoning", "id": "rs", "summary": [], "encrypted_content": "e"}]
            output += [
                {"type": "function_call", "id": f"f{i}", "call_id": f"t{i}", "name": n, "arguments": json.dumps(a)}
                for i, (n, a) in enumerate(calls)
            ]
            return {"id": "r", "object": "response", "model": "m", "status": "completed", "output": output}

        def reply(self, path):
            if self.status != 200:
                return {"type": "error", "error": self.error}
            answer = self.answer(self.calls[-1][2]) if callable(self.answer) else self.answer
            if isinstance(answer, list):
                return self.use_tools(path, answer)
            text = answer if isinstance(answer, str) else json.dumps(answer)
            if path == "/v1/messages":
                return {
                    "id": "m",
                    "type": "message",
                    "role": "assistant",
                    "model": "m",
                    "content": [
                        {"type": "thinking", "thinking": "Weighing it up.\n", "signature": "s"},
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
                    {
                        "type": "reasoning",
                        "id": "rs",
                        "summary": [{"type": "summary_text", "text": "**Weighing it up**\n\nHmm."}],
                    },
                    {"id": "o", "type": "message", "role": "assistant", "status": "completed", "content": content},
                ],
            }

    fake = Llm()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            fake.calls.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
            reply = fake.reply(self.path)
            if fake.refuse and (refused := fake.refuse(body)):
                reply, status = {"error": refused}, 400
            else:
                status = fake.status
            if body.get("stream") and status == 200:
                return self.stream(reply)
            answer = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def stream(self, reply):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for event in stream_events(reply):
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
                self.wfile.flush()
                time.sleep(fake.pause)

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
def exchanges(client):
    """Every exchange saved for the user, with what S3 has for it."""

    def load(user="ana"):
        with psycopg.connect(row_factory=psycopg.rows.dict_row) as conn:
            rows = conn.execute("SELECT * FROM exchanges WHERE user_id = %s ORDER BY created_at", (user,)).fetchall()
        s3 = boto3.client("s3")
        return [row | json.loads(s3.get_object(Bucket="exchanges", Key=row["s3_key"])["Body"].read()) for row in rows]

    return load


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
        body = {"description": f"{name} is coming", **changes}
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
        kimi.answer = answer or {"is_research": True, "reason": "", "research_paper_name": "Copper outlook"}
        return ana.post("/research-papers", json={"upload_id": upload_id, "file_name": name}, headers=headers)

    return add


@pytest.fixture
def google(monkeypatch):
    """Stands in for Google's sign-in and Gmail. `emails` holds what's in the mailbox: when each came, and its content."""

    class Google:
        HTTPError = httpx.HTTPError
        Response = httpx.Response

        def __init__(self):
            self.address, self.scope = "ana@example.com", "https://www.googleapis.com/auth/gmail.readonly"
            self.token_answer = None  # a (status, body) to answer instead of tokens
            self.emails, self.reads, self.fail_reads = {}, [], 0

        def post(self, url, data, timeout):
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

        def get(self, url, params, headers, timeout):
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
    monkeypatch.setattr("api.email_accounts.google.httpx", fake)
    monkeypatch.setattr("api.email_accounts.google.time.sleep", lambda _: None)
    return fake


@pytest.fixture
def connect(client, google):
    """Connects a Gmail account the way the web app does."""

    def connect(address="ana@example.com", user="ana"):
        headers = {"x-user-id": user}
        google.address = address
        url = client.post("/email-accounts/sign-in-link", json={"provider": "GMAIL"}, headers=headers).json()["url"]
        state = httpx.URL(url).params["state"]
        return client.post("/email-accounts", json={"code": "good", "state": state}, headers=headers)

    return connect
