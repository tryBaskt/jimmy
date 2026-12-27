"""Titan, on Bedrock, which turns text into vectors. Texts that mean about the same get vectors that are close together."""

import json
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

MODEL = "amazon.titan-embed-text-v2:0"
AT_ONCE = 4


class TitanUnavailable(Exception):
    """Titan didn't answer."""


def embed(texts: list[str], tries: int = 3) -> list[str]:
    """Each text's vector, written the way Postgres takes it."""
    config = Config(connect_timeout=2, read_timeout=5, retries={"mode": "adaptive", "total_max_attempts": tries})
    client = boto3.client("bedrock-runtime", config=config)

    def embed_one(text: str) -> str:
        body = json.dumps({"inputText": text, "dimensions": 1024, "normalize": True})
        return json.dumps(json.loads(client.invoke_model(modelId=MODEL, body=body)["body"].read())["embedding"])

    try:
        with ThreadPoolExecutor(AT_ONCE) as pool:
            return list(pool.map(embed_one, texts))
    except (BotoCoreError, ClientError) as error:
        raise TitanUnavailable(type(error).__name__) from error
