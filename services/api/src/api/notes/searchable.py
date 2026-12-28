"""Lets Jimmy search notes, a few paragraphs under a heading at a time."""

import io
import zipfile
from itertools import groupby
from uuid import UUID
from xml.etree import ElementTree

from api.notes import storage
from api.search.feature import Feature, Opened
from api.search.passages import Content, Passage, split
from jimmy_common import db
from jimmy_common.plugins.tools import Tool, parameters

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_NOTES = 100
# A Word file is a zip, so a small one can hold far more than it seems to
MAX_BYTES = 100 * 1024 * 1024


def read(note_id: UUID) -> Content | None:
    with db.connect() as conn:
        note = conn.execute("SELECT name, s3_key, updated_at FROM notes WHERE id = %s", (note_id,)).fetchone()
        accepted = conn.execute(
            "SELECT passage FROM note_comments WHERE note_id = %s AND status = 'ACCEPTED' AND passage IS NOT NULL",
            (note_id,),
        ).fetchall()
    if not note:
        return None
    from_jimmy = {line for row in accepted for line in row["passage"].splitlines()}
    paragraphs = read_paragraphs(storage.read(note["s3_key"])) if note["s3_key"] else []
    passages = []
    for (heading, by_jimmy), group in groupby(paragraphs, key=lambda p: (p[0], p[1] in from_jimmy)):
        passages += [
            Passage(
                text,
                f"under {heading}" if heading else "the start",
                written_by="JIMMY" if by_jimmy else "USER",
                about_user=not by_jimmy,
            )
            for text in split("\n\n".join(paragraph for _, paragraph in group))
        ]
    return Content(note["name"], note["updated_at"].date(), passages)


def read_paragraphs(file: bytes) -> list[tuple[str, str]]:
    """Each paragraph with text in a Word file, after the heading it's under. Headings are paragraphs too."""
    with zipfile.ZipFile(io.BytesIO(file)) as word:
        if word.getinfo("word/document.xml").file_size > MAX_BYTES:
            raise ValueError("The note is too big to read")
        document = ElementTree.fromstring(word.read("word/document.xml"))
    heading, paragraphs = "", []
    for paragraph in document.iter(f"{W}p"):
        text = "".join(
            (part.text or "") if part.tag == f"{W}t" else " "
            for part in paragraph.iter()
            if part.tag in (f"{W}t", f"{W}tab", f"{W}br")
        ).strip()
        style = paragraph.find(f"{W}pPr/{W}pStyle")
        if text and style is not None and style.get(f"{W}val", "").lower().startswith(("heading", "title")):
            heading = text
        if text:
            paragraphs.append((heading, text))
    return paragraphs


def open_note(user_id: str, note_id: UUID) -> Opened | None:
    with db.connect() as conn:
        note = conn.execute(
            "SELECT name, s3_key FROM notes WHERE id = %s AND user_id = %s", (note_id, user_id)
        ).fetchone()
    if not note:
        return None
    paragraphs = read_paragraphs(storage.read(note["s3_key"])) if note["s3_key"] else []
    return Opened(note["name"], "\n\n".join(text for _, text in paragraphs))


def list_notes(user_id: str, name_contains: str | None = None) -> list[dict]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT id, name, created_at::date AS created, updated_at::date AS last_edited FROM notes
            WHERE user_id = %s AND strpos(lower(name), lower(%s)) > 0 ORDER BY updated_at DESC LIMIT %s
            """,
            (user_id, name_contains or "", MAX_NOTES),
        ).fetchall()


FEATURE = Feature(
    type="NOTE",
    called="note",
    about="about_notes",
    count="SELECT count(*) FROM notes WHERE user_id = %s",
    read=read,
    open=open_note,
    lookups=(
        Tool(
            "list_notes",
            f"Lists the user's notes, last edited first, at most {MAX_NOTES}. Gives names and dates, not what they say.",
            parameters(
                name_contains={"type": ["string", "null"], "description": "Part of the note's name. Null for all."}
            ),
            list_notes,
            "Looking at your notes",
        ),
    ),
)
