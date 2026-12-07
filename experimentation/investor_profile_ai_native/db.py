"""Local SQLite database for investor-profile experiments.

    python db.py            # create/upgrade investor_profile_db.db
    python db.py --reset    # delete and recreate it

From code:  from db import connect;  conn = connect()
"""

import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).parent
DB_PATH = HERE / "investor_profile_db.db"
SCHEMA_PATH = HERE / "schema.sql"


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database (creating tables if needed) with dict-like rows and foreign keys on."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text())
    return conn


def main() -> None:
    if "--reset" in sys.argv:
        DB_PATH.unlink(missing_ok=True)
    with connect() as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    print(f"{DB_PATH}: {', '.join(t for t in tables if t != 'sqlite_sequence')}")


if __name__ == "__main__":
    main()
