import base64
import http.server
import json
import os
import sys
import threading
from pathlib import Path
from typing import ClassVar
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
os.environ |= {
    "AWS_DEFAULT_REGION": "us-east-1",
    "ECS_CLUSTER": "jimmy-dev2",
    "ROUTES": '{"plugins": "api"}',
    "SERVICE_NAME": "jimmy-dev2-{service}",
    "SERVICE_HOST": "127.0.0.1",
    "SOCKET_SERVICE": "api",
}
import handler as gateway


class Echo(http.server.BaseHTTPRequestHandler):
    """Stands in for the ECS service: answers with what it was sent."""

    received: ClassVar = []  # (path, body)

    def answer(self):
        body = self.rfile.read(int(self.headers.get("content-length", 0))).decode()
        self.received.append((self.path, body))
        reply = json.dumps(
            {"method": self.command, "path": self.path, "user": self.headers.get_all("x-user-id"), "body": body}
        ).encode()
        self.send_response(201)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(reply)

    do_GET = do_POST = do_PUT = do_DELETE = answer

    def log_message(self, *_):
        pass


@pytest.fixture
def ecs(monkeypatch):
    fake = Mock()
    fake.describe_services.return_value = {"services": [{"desiredCount": 0}]}
    monkeypatch.setattr(gateway, "ecs", fake)
    return fake


@pytest.fixture
def running(monkeypatch):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Echo)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(gateway, "PORT", server.server_port)
    yield
    server.shutdown()


@pytest.fixture
def stopped(monkeypatch):
    monkeypatch.setattr(gateway, "PORT", 1)


def event(method="GET", path="/plugins", body=None, encoded=False, **headers):
    return {
        "rawPath": path,
        "rawQueryString": "",
        "headers": headers,
        "body": body,
        "isBase64Encoded": encoded,
        "requestContext": {"http": {"method": method}, "authorizer": {"jwt": {"claims": {"sub": "ana"}}}},
    }


def test_passes_the_request_on_as_the_signed_in_user(ecs, running):
    body = base64.b64encode(b'{"api_key": "x"}').decode()
    reply = gateway.handler(
        event("PUT", "/plugins/anthropic/key", body, encoded=True, **{"x-user-id": "somebody-else"}), None
    )
    assert reply["statusCode"] == 201
    assert json.loads(base64.b64decode(reply["body"])) == {
        "method": "PUT",
        "path": "/plugins/anthropic/key",
        "user": ["ana"],
        "body": '{"api_key": "x"}',
    }
    ecs.update_service.assert_not_called()


@pytest.mark.parametrize(("verified", "email"), [("true", "ana@example.com"), ("false", None)])
def test_passes_on_only_a_verified_email_address(verified, email):
    request = event(**{"x-user-email": "somebody@else.com"})
    assert "x-user-email" not in gateway._headers(request)
    claims = request["requestContext"]["authorizer"]["jwt"]["claims"]
    claims |= {"email": "ana@example.com", "email_verified": verified}
    assert gateway._headers(request).get("x-user-email") == email


def test_starts_a_stopped_service_and_says_so(ecs, stopped):
    assert gateway.handler(event(), None)["statusCode"] == 503
    ecs.update_service.assert_called_once_with(cluster="jimmy-dev2", service="jimmy-dev2-api", desiredCount=1)


def test_does_not_start_it_twice(ecs, stopped):
    ecs.describe_services.return_value = {"services": [{"desiredCount": 1}]}
    assert gateway.handler(event(), None)["statusCode"] == 503
    ecs.update_service.assert_not_called()


def test_unknown_paths_reach_nothing(ecs, stopped):
    for path in ("/", "/health", "/nope"):
        assert gateway.handler(event(path=path), None)["statusCode"] == 404
    ecs.describe_services.assert_not_called()


def socket_event(event_type, **query):
    return {
        "requestContext": {
            "connectionId": "abc=",
            "eventType": event_type,
            "domainName": "x.execute-api.us-east-1.amazonaws.com",
            "stage": "live",
        },
        "queryStringParameters": query or None,
    }


def test_tells_the_service_about_connections(ecs, running):
    Echo.received.clear()
    assert gateway.handler(socket_event("CONNECT", **{"pass": "secret"}), None) == {"statusCode": 201}
    assert gateway.handler(socket_event("DISCONNECT"), None) == {"statusCode": 201}
    [(path, body), (closed_path, closed_body)] = Echo.received
    assert (path, json.loads(body)) == (
        "/sockets",
        {
            "connection_id": "abc=",
            "socket_pass": "secret",
            "endpoint": "https://x.execute-api.us-east-1.amazonaws.com/live",
        },
    )
    assert (closed_path, json.loads(closed_body)) == ("/sockets/closed", {"connection_id": "abc="})


def test_refuses_connections_while_the_service_is_off(ecs, stopped):
    assert gateway.handler(socket_event("CONNECT", **{"pass": "secret"}), None) == {"statusCode": 503}
    ecs.update_service.assert_not_called()


def test_browsers_cannot_reach_the_socket_requests(ecs, running):
    assert gateway.handler(event("POST", "/sockets"), None)["statusCode"] == 404
