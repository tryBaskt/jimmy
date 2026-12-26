"""What the agent knows about the user besides the note: their portfolios, watchlist, and research papers."""

from dataclasses import dataclass

from api.portfolios import profiles
from api.research_papers import storage
from jimmy_common import db

# The model only sees the names of the papers, and can ask to read this many of them
MAX_PAPERS = 2
MAX_PAPER_CHARS = 60_000
# The newest ones
MAX_PAPER_NAMES = 100
MAX_HOLDINGS = 15


@dataclass
class Paper:
    name: str
    s3_key: str


@dataclass
class Background:
    portfolios: list[dict]
    watchlist: list[dict]
    papers: list[Paper]

    def read(self, numbers: list[int]) -> list[dict]:
        """The text of these papers, by their number in the list, which starts at 1."""
        found = [self.papers[n - 1] for n in dict.fromkeys(numbers) if 1 <= n <= len(self.papers)]
        return [
            {"name": paper.name, "text": "\n\n".join(storage.read_pages(paper.s3_key))[:MAX_PAPER_CHARS]}
            for paper in found[:MAX_PAPERS]
        ]


def load(user_id: str) -> Background:
    with db.connect() as conn:
        portfolios = conn.execute(
            "SELECT id, name FROM portfolios WHERE user_id = %s ORDER BY created_at", (user_id,)
        ).fetchall()
        watchlist = conn.execute(
            """
            SELECT name, description, counts, does_not_count FROM research_watchlist
            WHERE user_id = %s AND status = 'ACTIVE' ORDER BY created_at DESC
            """,
            (user_id,),
        ).fetchall()
        papers = conn.execute(
            "SELECT file_name, s3_key FROM research_papers WHERE user_id = %s ORDER BY created_at DESC LIMIT %s",
            (user_id, MAX_PAPER_NAMES),
        ).fetchall()
    return Background(
        portfolios=[_portfolio(row["name"], profiles.list_for_portfolio(row["id"])) for row in portfolios],
        watchlist=[dict(row) for row in watchlist],
        papers=[Paper(row["file_name"], row["s3_key"]) for row in papers],
    )


def _portfolio(name: str, saved: list[profiles.SavedProfile]) -> dict:
    if not saved:
        return {"name": name}
    newest = saved[-1]
    return {
        "name": name,
        "month": newest.report_month,
        "summary": newest.profile.summary,
        "findings": {
            trait_name: trait.finding
            for trait_name, trait in newest.profile.traits.items()
            if trait.status in ("SHOWN", "INFERRED")
        },
        "largest_holdings": [
            {"name": holding.name, "weight_pct": holding.weight_pct}
            for holding in newest.profile.holdings[:MAX_HOLDINGS]
        ],
        "latest_decisions": [decision.summary for decision in newest.profile.months[-1].decisions]
        if newest.profile.months
        else [],
    }
