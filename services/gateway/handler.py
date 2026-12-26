"""Pass each API request on to the ECS service that handles it, starting the service first if it's at 0.

API Gateway has already checked the user's Cognito login. While a service starts, the answer is 503 and the web app
tries again: API Gateway gives up after 30 seconds, and a cold start can take longer than that.

It also tells the service when a WebSocket connection opens or closes. The service checks the pass each one is opened with.
"""

import base64
import http.client
import json
import os
from urllib.parse import quote

import boto3
from botocore.config import Config

CLUSTER = os.environ["ECS_CLUSTER"]
# First part of the path -> service name, e.g. {"plugins": "api"}
ROUTES = json.loads(os.environ["ROUTES"])
# {service} is filled in, e.g. "jimmy-dev2-{service}" and "{service}.jimmy-dev2.internal"
SERVICE_NAME = os.environ["SERVICE_NAME"]
SERVICE_HOST = os.environ["SERVICE_HOST"]
# The service that keeps track of the WebSocket connections
SOCKET_SERVICE = os.environ["SOCKET_SERVICE"]
PORT = 8000

# The Lambda's only way out of the network is IPv6, which the dual-stack address supports
ecs = boto3.client("ecs", config=Config(use_dualstack_endpoint=True, connect_timeout=3, read_timeout=5))


def handler(event, _context):
    if "connectionId" in event["requestContext"]:
        return {"statusCode": _socket(event)}

    path = event["rawPath"]
    service = ROUTES.get(path.split("/")[1])
    if not service:
        return _reply(404, {"detail": "Not found"})

    connection = http.client.HTTPConnection(SERVICE_HOST.format(service=service), PORT, timeout=2)
    try:
        connection.connect()
    except OSError:
        _start(service)
        return _reply(503, {"detail": "Starting up"}, {"retry-after": "3"})

    try:
        connection.sock.settimeout(24)
        connection.request(event["requestContext"]["http"]["method"], _url(event), _body(event), _headers(event))
        response = connection.getresponse()
        return {
            "statusCode": response.status,
            "headers": {"content-type": response.getheader("content-type", "application/json")},
            "body": base64.b64encode(response.read()).decode(),
            "isBase64Encoded": True,
        }
    except OSError, http.client.HTTPException:
        # The request may have gone through, so don't invite a retry
        return _reply(504, {"detail": "The service took too long to answer"})
    finally:
        connection.close()


def _socket(event):
    """Returns a status code. Any but 2xx refuses a new connection, and the web app tries again."""
    context = event["requestContext"]
    if context["eventType"] == "CONNECT":
        # The web app has just asked the service for the pass, so it's running
        return _tell_service(
            "/sockets",
            {
                "connection_id": context["connectionId"],
                "socket_pass": (event.get("queryStringParameters") or {}).get("pass", ""),
                "endpoint": f"https://{context['domainName']}/{context['stage']}",
            },
        )
    return _tell_service("/sockets/closed", {"connection_id": context["connectionId"]})


def _tell_service(path, body):
    connection = http.client.HTTPConnection(SERVICE_HOST.format(service=SOCKET_SERVICE), PORT, timeout=2)
    try:
        connection.connect()
        connection.sock.settimeout(24)
        connection.request("POST", path, json.dumps(body), {"content-type": "application/json"})
        return connection.getresponse().status
    except OSError, http.client.HTTPException:
        return 503
    finally:
        connection.close()


def _start(service):
    name = SERVICE_NAME.format(service=service)
    current = ecs.describe_services(cluster=CLUSTER, services=[name])["services"][0]
    if current["desiredCount"] == 0:
        ecs.update_service(cluster=CLUSTER, service=name, desiredCount=1)


def _url(event):
    path = quote(event["rawPath"], safe="/%:@!$&'()*+,;=~")
    query = event.get("rawQueryString")
    return f"{path}?{query}" if query else path


def _body(event):
    body = event.get("body")
    if body is None:
        return None
    return base64.b64decode(body) if event.get("isBase64Encoded") else body.encode()


def _headers(event):
    # Only these are passed on, so nobody can send their own x-user-id or x-user-email
    claims = event["requestContext"]["authorizer"]["jwt"]["claims"]
    headers = {
        "content-type": event["headers"].get("content-type", "application/json"),
        "x-user-id": claims["sub"],
    }
    # Only ID tokens have an email address. Users can change it to one they don't own, until Cognito verifies it.
    if claims.get("email_verified") == "true":
        headers["x-user-email"] = claims["email"]
    return headers


def _reply(status, body, headers=None):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", **(headers or {})},
        "body": json.dumps(body),
    }
