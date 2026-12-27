"""The prompts, in DynamoDB. The newest version of each is the live one, and a version never changes once it's added.

Whatever a model writes is saved with the versions of the prompts behind it, as `prompt_versions`:
{"group_changes_into_decisions": 2, "explain_portfolio_decision": 1}.
"""

import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

log = logging.getLogger(__name__)

# How long a new version can take to go live
CACHE_SECONDS = 60

# Version 1 of each prompt. Each deploy adds the ones that aren't in the table yet.
FIRST_VERSIONS = Path(__file__).parent / "first_versions"

# Every prompt, and what code fills in where it says {name}
PLACEHOLDERS: dict[str, set[str]] = {
    "check_and_name_idea": {"name_length"},
    "check_is_research_paper": set(),
    "check_possible_duplicate": set(),
    "find_research_links_in_email": set(),
    "score_paper_to_idea": {"max_quotes"},
    "score_paper_to_portfolio": {"max_quotes"},
    # docs/portfolio-prompts.md explains these
    "read_monthly_statement": set(),
    "reread_monthly_statement": {"read_monthly_statement"},
    "describe_new_holdings": set(),
    "group_changes_into_decisions": {"searches_left"},
    "explain_portfolio_decision": set(),
    "write_portfolio_profile": {"traits"},
    "comment_on_new_paragraphs": {"max_papers"},
    "introduce_jimmy": {"rounds", "features"},
    "answer_in_note": set(),
    "learn_about_user": set(),
    # What Jimmy is told about each feature
    "about_research_papers": set(),
    "about_notes": set(),
    "about_watchlist": set(),
    "about_portfolios": set(),
    "about_chats": set(),
}

type Versions = dict[str, int]


class PromptUnavailable(Exception):
    """The prompt couldn't be loaded."""


class NotPublished(Exception):
    """The message says what's wrong, for whoever wrote the prompt."""


@dataclass(frozen=True)
class Prompt:
    id: str
    version: int
    text: str

    def fill(self, **values: object) -> str:
        text = self.text
        for name, value in values.items():
            text = text.replace(f"{{{name}}}", str(value))
        return text


_cache: dict[str, tuple[float, Prompt]] = {}


def load(prompt_id: str) -> Prompt:
    """The live version. If DynamoDB doesn't answer, it's the last one loaded, or PromptUnavailable without one."""
    loaded_at, cached = _cache.get(prompt_id, (0, None))
    if cached and time.time() - loaded_at < CACHE_SECONDS:
        return cached
    try:
        newest = _find_newest(prompt_id)
    except (BotoCoreError, ClientError) as error:
        log.warning("Couldn't load the prompt %s: %s", prompt_id, type(error).__name__)
        if cached:
            return cached
        raise PromptUnavailable from error
    if not newest:
        log.error("The prompt %s has no versions", prompt_id)
        raise PromptUnavailable
    _cache[prompt_id] = (time.time(), newest)
    return newest


def versions(*prompts: Prompt) -> Versions:
    return {prompt.id: prompt.version for prompt in prompts}


def publish(prompt_id: str, text: str, note: str) -> int:
    """Add the text as the next version, which makes it the live one. Returns its number."""
    text = text.strip()
    if not text:
        raise NotPublished("The file is empty.")
    _check_placeholders(prompt_id, text)
    newest = _find_newest(prompt_id)
    version = newest.version + 1 if newest else 1
    _add(prompt_id, version, text, note)
    return version


def add_first_versions() -> None:
    for prompt_id in PLACEHOLDERS:
        try:
            _add(prompt_id, 1, (FIRST_VERSIONS / f"{prompt_id}.md").read_text().strip(), "The first version")
        except ClientError as error:
            if error.response["Error"]["Code"] != "ConditionalCheckFailedException":  # it's already there
                raise


def _check_placeholders(prompt_id: str, text: str) -> None:
    expected, found = PLACEHOLDERS[prompt_id], set(re.findall(r"\{(\w+)\}", text))
    if missing := expected - found:
        raise NotPublished(f"It needs {', '.join(f'{{{name}}}' for name in sorted(missing))}.")
    if unknown := found - expected:
        raise NotPublished(f"Nothing fills in {', '.join(f'{{{name}}}' for name in sorted(unknown))}.")


def _find_newest(prompt_id: str) -> Prompt | None:
    items = boto3.client("dynamodb").query(
        TableName=os.environ["PROMPTS_TABLE"],
        KeyConditionExpression="prompt_id = :id",
        ExpressionAttributeValues={":id": {"S": prompt_id}},
        ScanIndexForward=False,
        Limit=1,
        ConsistentRead=True,
    )["Items"]
    return Prompt(prompt_id, int(items[0]["version"]["N"]), items[0]["text"]["S"]) if items else None


def _add(prompt_id: str, version: int, text: str, note: str) -> None:
    boto3.client("dynamodb").put_item(
        TableName=os.environ["PROMPTS_TABLE"],
        Item={
            "prompt_id": {"S": prompt_id},
            "version": {"N": str(version)},
            "text": {"S": text},
            "note": {"S": note},
            "created_at": {"S": datetime.now(UTC).isoformat()},
        },
        ConditionExpression="attribute_not_exists(prompt_id)",  # never replace a version
    )
