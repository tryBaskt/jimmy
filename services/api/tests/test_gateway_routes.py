"""The gateway only passes on the paths in its list, so each of the API's paths has to be there."""

import re
from pathlib import Path

GATEWAY = Path(__file__).parents[3] / "infra/stacks/gateway/main.tf"
# The gateway calls these itself, and the service's health check doesn't go through it
INTERNAL = {"sockets", "health"}


def test_the_gateway_passes_on_every_path(client):
    listed = re.search(r"routes = \{(.*?)\n  \}", GATEWAY.read_text(), re.DOTALL)[1]
    paths = {path.split("/")[1] for path in client.get("/openapi.json").json()["paths"]}
    assert paths - INTERNAL == set(re.findall(r"^\s*([\w-]+)\s*=", listed, re.MULTILINE))
