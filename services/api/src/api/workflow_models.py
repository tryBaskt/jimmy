"""Which model each workflow uses, in the workflow_models table. Run it to see them, or to switch one: services/README.md
says how. The code reads the table on each call, so a switch needs no deploy.

Watchlist checks aren't in it, since users pick a model for each idea. Neither is Titan, which makes the vectors for search:
another model's can't be compared with the ones already saved.
"""

import argparse
import os
from typing import Literal, get_args

import boto3

from jimmy_common import db, plugins

Workflow = Literal[
    "JIMMY",
    "NOTES",
    "EMAIL_SCANS",
    "PAPER_DUPLICATES",
    "PORTFOLIO_PROFILES",
    "PORTFOLIO_CHECKS",
    "IDEA_CHECK",
    "PAPER_CHECK",
    "LEARNING",
]


class NotSwitched(Exception):
    """The message says what's wrong, for whoever is switching."""


def find_bedrock_model(workflow: Workflow) -> str:
    """For the workflows that don't run on the user's key."""
    with db.connect() as conn:
        return conn.execute(
            "SELECT model FROM workflow_models WHERE workflow = %s AND provider = 'bedrock'", (workflow,)
        ).fetchone()["model"]


def list_all() -> list[dict]:
    with db.connect() as conn:
        return conn.execute(
            "SELECT workflow, provider, model FROM workflow_models ORDER BY workflow, priority"
        ).fetchall()


def switch(workflow: Workflow, provider: str, model: str, first: bool = False) -> None:
    """`first` makes users with a key for several of the workflow's providers use this one."""
    if provider != "bedrock" and plugins.provider_of(model) != provider:
        raise NotSwitched(f"{model} isn't one of {provider}'s models.")
    with db.connect() as conn:
        if not conn.execute(
            """
            UPDATE workflow_models SET model = %s, updated_at = now()
            WHERE workflow = %s AND provider = %s RETURNING model
            """,
            (model, workflow, provider),
        ).fetchone():
            raise NotSwitched(f"{workflow} doesn't run on {provider}.")
        if first:
            conn.execute(
                """
                UPDATE workflow_models SET priority = CASE WHEN provider = %s THEN 1 ELSE priority + 1 END
                WHERE workflow = %s
                """,
                (provider, workflow),
            )


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m api.workflow_models", description="Shows or switches the models.")
    parser.add_argument("environment", help="such as dev2")
    parser.add_argument("workflow", nargs="?", choices=get_args(Workflow))
    parser.add_argument("provider", nargs="?", help="anthropic, openai, or bedrock")
    parser.add_argument("model", nargs="?", help="such as claude-opus-5-6")
    parser.add_argument("--first", action="store_true", help="use this provider first for users with several keys")
    options = parser.parse_args()
    if options.workflow and not options.model:
        parser.error("a workflow needs a provider and a model")
    _connect_to(options.environment)
    if options.workflow:
        try:
            switch(options.workflow, options.provider, options.model, options.first)
        except NotSwitched as error:
            parser.error(str(error))
    for row in list_all():
        print(f"{row['workflow']:<20}{row['provider']:<12}{row['model']}")


def _connect_to(environment: str) -> None:
    """Through the Data API, since the database is in a private network."""
    [cluster] = boto3.client("rds").describe_db_clusters(DBClusterIdentifier=f"jimmy-{environment}")["DBClusters"]
    os.environ |= {
        "DB_CLUSTER_ARN": cluster["DBClusterArn"],
        "DB_SECRET_ARN": cluster["MasterUserSecret"]["SecretArn"],
        "PGDATABASE": cluster["DatabaseName"],
    }


if __name__ == "__main__":
    main()
