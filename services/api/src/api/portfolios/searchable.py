"""Lets Jimmy search portfolio profiles: each finding, and each decision with its likely reasons."""

from calendar import monthrange
from datetime import date
from uuid import UUID

from api.portfolios import profiles
from api.search.passages import Content, Passage
from jimmy_common import db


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
