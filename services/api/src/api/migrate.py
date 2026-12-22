"""Updates the tables. Each deploy runs this in a Lambda before anything else moves to the new version
(infra/stacks/api/migrations.tf). The service also does it when it starts, which is how it happens locally."""

from pathlib import Path

from jimmy_common import db

FOLDER = Path(__file__).parent / "migrations"


def handler(event: dict, context) -> None:
    db.migrate("api", FOLDER)
