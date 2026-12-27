"""When each email account is scanned. Every account has its own EventBridge schedule, which puts a message on the email
scans queue."""

import json
import os
from typing import Literal

import boto3
from botocore.exceptions import ClientError

from api.plugins import llm_access
from jimmy_common import db

Frequency = Literal["EVERY_4_HOURS", "EVERY_8_HOURS", "DAILY", "WEEKLY", "EVERY_2_WEEKS", "MONTHLY"]

EXPRESSIONS: dict[Frequency, str] = {
    "EVERY_4_HOURS": "rate(4 hours)",
    "EVERY_8_HOURS": "rate(8 hours)",
    "DAILY": "rate(1 day)",
    "WEEKLY": "rate(7 days)",
    "EVERY_2_WEEKS": "rate(14 days)",
    "MONTHLY": "rate(30 days)",
}


def update(user_id: str) -> None:
    """Make the user's schedules match their accounts and keys. Call this after changing either.

    Only accounts of users with a key for the model that reads emails are scanned.
    """
    has_key = llm_access.model_name_for(user_id, "EMAIL_SCANS") is not None
    with db.connect() as conn:
        accounts = conn.execute(
            """
            UPDATE email_accounts
            SET scan_since = CASE WHEN %s AND status <> 'INACTIVE' THEN coalesce(scan_since, now()) END
            WHERE user_id = %s
            RETURNING id, scan_since IS NOT NULL AS is_scanned, scan_frequency
            """,
            (has_key, user_id),
        ).fetchall()
    for account in accounts:
        if account["is_scanned"]:
            _save(str(account["id"]), EXPRESSIONS[account["scan_frequency"]])
        else:
            _delete(str(account["id"]))


def _save(account_id: str, expression: str) -> None:
    scheduler = boto3.client("scheduler")
    schedule = {
        "GroupName": os.environ["SCAN_SCHEDULE_GROUP"],
        "Name": account_id,
        "ScheduleExpression": expression,
        "FlexibleTimeWindow": {"Mode": "OFF"},
        "Target": {
            "Arn": os.environ["EMAIL_SCANS_QUEUE_ARN"],
            "RoleArn": os.environ["SCAN_SCHEDULE_ROLE_ARN"],
            "Input": json.dumps({"email_account_id": account_id}),
        },
    }
    try:
        current = scheduler.get_schedule(GroupName=schedule["GroupName"], Name=account_id)
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceNotFoundException":
            raise
        scheduler.create_schedule(**schedule)
        return
    if current["ScheduleExpression"] != expression:  # saving it again would start its wait over
        scheduler.update_schedule(**schedule)


def _delete(account_id: str) -> None:
    try:
        boto3.client("scheduler").delete_schedule(GroupName=os.environ["SCAN_SCHEDULE_GROUP"], Name=account_id)
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceNotFoundException":
            raise
