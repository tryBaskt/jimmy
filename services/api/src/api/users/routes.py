"""Jimmy's users. Cognito keeps their passwords, and this only records who they are."""

from typing import Annotated

from fastapi import APIRouter, Header

from jimmy_common import db
from jimmy_common.service import UserId

router = APIRouter(prefix="/users")


# The gateway sets this header if the request came with an ID token whose email address Cognito has verified
@router.put("/me", status_code=204)
def save_me(user_id: UserId, x_user_email: Annotated[str, Header()]) -> None:
    """Save the signed-in user. The web app calls this each time it opens, so a new user is saved right after sign-up."""
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO users (id, email) VALUES (%s, %s)
            ON CONFLICT (id) DO UPDATE SET email = excluded.email, updated_at = now()
            WHERE users.email <> excluded.email
            """,
            (user_id, x_user_email),
        )
