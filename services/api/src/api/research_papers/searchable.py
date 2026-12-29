"""Lets Jimmy search research papers, page by page."""

import re
from datetime import date, datetime
from uuid import UUID

from api.research_papers import duplicates, storage
from api.search.feature import Feature, Opened
from api.search.passages import Content, Passage, split
from jimmy_common import db
from jimmy_common.plugins.tools import Tool, date_parameter, parameters

MAX_PAPERS = 100
MAX_MATCHES = 50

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
            "SELECT coalesce(research_paper_name, file_name) AS name, s3_key, created_at FROM research_papers WHERE id = %s",
            (paper_id,),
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
    return Content(paper["name"], find_date(pages[0], added) or added, passages)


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


def open_paper(user_id: str, paper_id: UUID) -> Opened | None:
    with db.connect() as conn:
        paper = conn.execute(
            "SELECT coalesce(research_paper_name, file_name) AS name, s3_key FROM research_papers"
            " WHERE id = %s AND user_id = %s",
            (paper_id, user_id),
        ).fetchone()
    if not paper:
        return None
    pages = duplicates.without_repeated_lines(storage.read_pages(paper["s3_key"]))
    return Opened(paper["name"], "\n\n".join(f"Page {number}\n{page}" for number, page in enumerate(pages, 1)))


def list_papers(
    user_id: str, name_contains: str | None = None, start: str | None = None, end: str | None = None
) -> list[dict]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT id, coalesce(research_paper_name, file_name) AS name, created_at::date AS added FROM research_papers
            WHERE user_id = %s AND strpos(lower(concat_ws(' ', research_paper_name, file_name)), lower(%s)) > 0
              AND (%s::date IS NULL OR created_at::date >= %s::date)
              AND (%s::date IS NULL OR created_at::date <= %s::date)
            ORDER BY created_at DESC LIMIT %s
            """,
            (user_id, name_contains or "", start, start, end, end, MAX_PAPERS),
        ).fetchall()


def list_matches(user_id: str, item_id: str | None = None) -> list[dict]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT p.id AS paper_id, coalesce(p.research_paper_name, p.file_name) AS paper, m.* FROM research_papers p JOIN (
                SELECT c.research_paper_id, 'WATCHLIST' AS compared_with_type, w.id AS compared_with_id,
                       w.name AS compared_with, c.match_pct AS score, c.direction, c.explanation, c.evidence
                FROM watchlist_check c JOIN research_watchlist w ON w.id = c.watchlist_id WHERE c.status = 'DONE'
                UNION ALL
                SELECT c.research_paper_id, 'PORTFOLIO', f.id, f.name, c.score, NULL, c.explanation, c.evidence
                FROM portfolio_checks c JOIN portfolios f ON f.id = c.portfolio_id WHERE c.status = 'DONE'
            ) m ON m.research_paper_id = p.id
            WHERE p.user_id = %s AND (%s::uuid IS NULL OR %s::uuid IN (p.id, m.compared_with_id))
            ORDER BY m.score DESC, p.created_at DESC LIMIT %s
            """,
            (user_id, item_id, item_id, MAX_MATCHES),
        ).fetchall()


FEATURE = Feature(
    type="RESEARCH_PAPER",
    called="research paper",
    about="about_research_papers",
    count="SELECT count(*) FROM research_papers WHERE user_id = %s",
    read=read,
    open=open_paper,
    lookups=(
        Tool(
            "list_papers",
            f"Lists the user's research papers, last added first, at most {MAX_PAPERS}. Gives their names and the dates they "
            "were added, not what they say.",
            parameters(
                name_contains={
                    "type": ["string", "null"],
                    "description": "Part of the paper's or its file's name. Null for all.",
                },
                start=date_parameter("Added on or after"),
                end=date_parameter("Added on or before"),
            ),
            list_papers,
            "Looking at your research papers",
        ),
        Tool(
            "list_matches",
            "Lists how well the user's papers match their watchlist ideas and fit their portfolios, best first, with the "
            f"reason and quotes. At most {MAX_MATCHES}. The scores are from 0 to 100.",
            parameters(
                item_id={
                    "type": ["string", "null"],
                    "description": "The ID of one paper, idea, or portfolio. Null for all.",
                }
            ),
            list_matches,
            "Looking at how your papers match your ideas",
        ),
    ),
)
