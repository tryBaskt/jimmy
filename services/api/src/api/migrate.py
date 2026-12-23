"""Updates the tables, and adds the first version of new prompts. Each deploy runs this in a Lambda before anything else
moves to the new version (infra/stacks/api/migrations.tf). The service also updates the tables when it starts, which is
how it happens locally."""

from pathlib import Path

from api.prompts import store
from jimmy_common import db

FOLDER = Path(__file__).parent / "migrations"


def handler(event: dict, context) -> None:
    db.migrate("api", FOLDER)
    store.add_first_versions()
