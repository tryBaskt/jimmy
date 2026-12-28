"""Lets Jimmy search portfolio profiles: each finding, and each decision with its likely reasons."""

from calendar import monthrange
from datetime import date
from uuid import UUID

from api.portfolios import profiles
from api.search.feature import Feature, Opened
from api.search.passages import Content, Passage
from jimmy_common import db
from jimmy_common.plugins.tools import Tool, parameters


def read(portfolio_id: UUID) -> Content | None:
    with db.connect() as conn:
        portfolio = conn.execute("SELECT name FROM portfolios WHERE id = %s", (portfolio_id,)).fetchone()
    saved = profiles.list_for_portfolio(portfolio_id) if portfolio else []
    if not saved:
        return None
    latest = saved[-1]
    texts = [("profile, summary", latest.profile.summary)]
    for name, trait in latest.profile.traits.items():
        if trait.status in ("SHOWN", "INFERRED"):
            title = name.replace("_", " ").capitalize()
            texts.append((f"profile, {title.lower()}", f"{title}: {trait.finding}"))
    for month in profiles.all_months(saved):
        texts += [(f"decisions in {month.month}", _describe(decision)) for decision in month.decisions]
    year, month = map(int, latest.report_month.split("-"))
    return Content(
        portfolio["name"],
        date(year, month, monthrange(year, month)[1]),
        # Jimmy's words, but about what the user really did
        [Passage(text, place, written_by="JIMMY", about_user=True) for place, text in texts],
    )


def _describe(decision: profiles.Decision) -> str:
    changes = [
        f"{change.name or change.symbol} went from {change.before_pct:.1f}% to {change.after_pct:.1f}%."
        for change in decision.changes
    ]
    reasons = [f"Likely reason, {r.confidence.lower()} confidence: {r.reason}" for r in decision.reasons]
    return "\n".join([decision.title, *changes, decision.summary, *reasons])


def open_portfolio(user_id: str, portfolio_id: UUID) -> Opened | None:
    content = read(portfolio_id) if _name(user_id, portfolio_id) else None
    if not content:
        return None
    return Opened(content.name, "\n\n".join(f"{p.place}\n{p.text}" for p in content.passages))


def list_portfolios(user_id: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, name FROM portfolios WHERE user_id = %s ORDER BY created_at", (user_id,)
        ).fetchall()
    return [
        row | {"months": [m.month for m in profiles.all_months(profiles.list_for_portfolio(row["id"]))]} for row in rows
    ]


def get_portfolio_month(user_id: str, portfolio_id: str, month: str | None = None) -> dict:
    """The holdings are only saved for the latest month of each upload."""
    name = _name(user_id, UUID(portfolio_id))
    saved = profiles.list_for_portfolio(UUID(portfolio_id)) if name else []
    if not saved:
        raise ValueError("There's no such portfolio, or it has no profile yet")
    month = month or saved[-1].report_month
    numbers = {m.month: m.numbers for m in profiles.all_months(saved)}
    holdings = {profile.report_month: profile.profile.holdings for profile in saved}
    return {
        "portfolio": name,
        "month": month,
        "numbers": numbers.get(month),
        "holdings": [h.model_dump(include={"symbol", "name", "weight_pct"}) for h in holdings.get(month, [])] or None,
        "months_with_numbers": list(numbers),
        "months_with_holdings": sorted(holdings),
    }


def _name(user_id: str, portfolio_id: UUID) -> str | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT name FROM portfolios WHERE id = %s AND user_id = %s", (portfolio_id, user_id)
        ).fetchone()
    return row["name"] if row else None


FEATURE = Feature(
    type="PORTFOLIO",
    called="portfolio",
    about="about_portfolios",
    count="SELECT count(*) FROM portfolios WHERE user_id = %s",
    read=read,
    open=open_portfolio,
    lookups=(
        Tool(
            "list_portfolios",
            "Lists the user's portfolios, with their IDs, and the months each has statements for.",
            parameters(),
            list_portfolios,
            "Looking at your portfolios",
        ),
        Tool(
            "get_portfolio_month",
            "Gets one portfolio's exact numbers for a month, and its holdings with their weights in percent, largest first. "
            "Use this for any question about what they own or how much. Holdings are only kept for some months, which it "
            "lists.",
            parameters(
                portfolio_id={"type": "string", "description": "From list_portfolios"},
                month={"type": ["string", "null"], "description": "As YYYY-MM. Null for the latest."},
            ),
            get_portfolio_month,
            "Looking at your holdings",
        ),
    ),
)
