"""Lets Jimmy search research papers, page by page."""

import re
from datetime import date, datetime
from uuid import UUID

from api.research_papers import duplicates, storage
from api.search.passages import Content, Passage, split
from jimmy_common import db

MONTH = (
    r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?"
    r"|Nov(?:ember)?|Dec(?:ember)?)\b\.?"
)
# Each finds a day, a month, and a year. Papers that only give a month count from its first day.
DATES = [
    re.compile(rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)? (?P<month>{MONTH}),? (?P<year>\d{{4}})\b", re.IGNORECASE),
    re.compile(rf"\b(?P<month>{MONTH}) (?P<day>\d{{1,2}})(?:st|nd|rd|th)?,? (?P<year>\d{{4}})\b", re.IGNORECASE),
    re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})\b"),
]
MONTH_ONLY = [re.compile(rf"\b(?P<month>{MONTH}),? (?P<year>\d{{4}})\b", re.IGNORECASE)]


def read(paper_id: UUID) -> Content | None:
    with db.connect() as conn:
        paper = conn.execute(
            "SELECT file_name, s3_key, created_at FROM research_papers WHERE id = %s", (paper_id,)
        ).fetchone()
    if not paper:
        return None
    pages = storage.read_pages(paper["s3_key"])
    added = paper["created_at"].date()
    passages = [
        Passage(text, f"page {number}", written_by="SOMEONE_ELSE", about_user=False)
        for number, page in enumerate(duplicates.without_repeated_lines(pages), 1)
        for text in split(page)
    ]
    return Content(paper["file_name"], find_date(pages[0], added) or added, passages)


def find_date(first_page: str, added: date) -> date | None:
    """When the paper was published: the first date on its first page that isn't after it was added."""
    for patterns in (DATES, MONTH_ONLY):
        matches = sorted((m for pattern in patterns for m in pattern.finditer(first_page)), key=lambda m: m.start())
        for match in matches:
            found = match.groupdict()
            month = found["month"][:3]
            try:
                day = datetime.strptime(
                    f"{found.get('day', 1)} {month.strip('.')} {found['year']}",
                    "%d %m %Y" if month.isdigit() else "%d %b %Y",
                ).date()
            except ValueError:
                continue
            if date(1950, 1, 1) <= day <= added:
                return day
    return None
