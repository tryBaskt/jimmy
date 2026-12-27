"""Kimi K3, on Bedrock, which checks what users add. Its calls go on Jimmy's AWS bill, not the user's key. The
workflow_models table can name another Bedrock model."""

import json
import logging

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel

from api import exchanges, workflow_models

log = logging.getLogger(__name__)


class KimiUnavailable(Exception):
    """Kimi didn't give a usable answer."""


def ask[Answer: BaseModel](
    user_id: str,
    workflow: workflow_models.Workflow,
    instructions: str,
    data: dict,
    answer_type: type[Answer],
    exchange: exchanges.Exchange,
) -> Answer:
    """Send the data as JSON, and get an answer with the fields of `answer_type`. The exchange is saved."""
    model = workflow_models.find_bedrock_model(workflow)
    question, text = json.dumps(data, ensure_ascii=False), None
    # Bedrock often turns away calls made close together, so try again. The gateway waits 24 seconds in all.
    config = Config(connect_timeout=2, read_timeout=6, retries={"mode": "standard", "total_max_attempts": 3})
    answer_format = {**answer_type.model_json_schema(), "additionalProperties": False}
    try:
        response = boto3.client("bedrock-runtime", config=config).converse(
            modelId=model,
            system=[{"text": instructions}],
            messages=[{"role": "user", "content": [{"text": question}]}],
            inferenceConfig={"maxTokens": 3000},
            outputConfig={
                "textFormat": {
                    "type": "json_schema",
                    "structure": {"jsonSchema": {"name": "answer", "schema": json.dumps(answer_format)}},
                }
            },
        )
        # Its thinking comes back too, in a block without text
        text = "".join(block.get("text", "") for block in response["output"]["message"]["content"])
        return answer_type.model_validate_json(text)
    except (BotoCoreError, ClientError, ValueError) as error:
        log.warning("Kimi didn't answer: %s", type(error).__name__)
        raise KimiUnavailable from error
    finally:
        exchanges.save(user_id, exchange, model, instructions, question, text)
