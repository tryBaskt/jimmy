"""The LangGraph graph that works out the likely reasons for one month's meaningful changes:

    group -> search -> explain (it can ask for one more search) -> finish

An upload's months each go through it at the same time.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from api.exchanges import Exchange
from api.plugins import llm_access
from api.portfolios import calculate
from api.portfolios.answers import Explanation, Plan, ask
from api.portfolios.facts import Facts
from api.portfolios.profiles import Decision, Reason, Source, WeightChange
from api.prompts.store import Prompt, versions
from jimmy_common import plugins
from jimmy_common.plugins import bigdata

log = logging.getLogger(__name__)

# In each month. Searches cost the user money.
MAX_SEARCHES = 3
DAYS_BEFORE_TRADE = 14
MAX_ARTICLE_CHARACTERS = 3_000


@dataclass
class Draft:
    """A decision while its reasons are being worked out."""

    title: str
    what_changed: str
    changes: list[calculate.Change]
    search: str  # still to do, or empty
    trades: list[dict]
    articles: dict[str, bigdata.Article] = field(default_factory=dict)  # by ID
    explanation: Explanation | None = None
    asked_again: bool = False


class State(TypedDict, total=False):
    model: llm_access.ResearchModel
    prompts: dict[str, Prompt]
    news_key: str | None
    month: str
    calculated: calculate.Month
    numbers: dict[str, str]
    about: dict[str, dict]  # what each security is
    earlier_decisions: list[tuple[str, Decision]]  # (month, decision), from profiles already saved
    earlier_changes: list[tuple[str, calculate.Change]]  # from the upload's earlier months, which have no decisions yet
    facts: Facts
    drafts: list[Draft]
    searches_left: int
    decisions: list[Decision]


def run(state: State) -> list[Decision]:
    """Takes the first 9 fields of the state. Raises any of the errors in llm_access.ERRORS."""
    if not state["calculated"].changes:
        return []
    left = MAX_SEARCHES if state["news_key"] else 0
    return GRAPH.invoke({**state, "facts": Facts(), "searches_left": left})["decisions"]


def group(state: State) -> State:
    changes = {f"C{number}": change for number, change in enumerate(state["calculated"].changes, 1)}
    data = [
        {
            "id": id,
            "symbol": change.symbol,
            "name": change.name,
            "kind": change.kind,
            "weight_before": f"{change.before_pct:.1f}%",
            "weight_after": f"{change.after_pct:.1f}%",
            "trade_dates": sorted({trade.date for trade in change.trades}),
            "what_it_is": state["about"].get(change.symbol, {}).get("what_it_is", "unknown"),
        }
        for id, change in changes.items()
    ]
    prompt = state["prompts"]["group_changes_into_decisions"]
    instructions = prompt.fill(searches_left=state["searches_left"])
    exchange = Exchange("PORTFOLIOS", versions(prompt), leave_out=("question",))
    plan = ask(state["model"], instructions, {"changes": data}, Plan, exchange)

    trades = state["facts"].trades(state["calculated"].trades, state["month"])
    drafts = []
    for planned in plan.decisions:
        ids = [id for id in dict.fromkeys(planned.change_ids) if id in changes]
        if ids:
            theirs = [changes.pop(id) for id in ids]  # so that no change is in two decisions
            drafts.append(_draft(state, trades, planned.title, planned.what_changed, theirs, planned.search.strip()))
    verbs = {"NEW": "Bought", "EXIT": "Sold all of", "ADDED": "Added to", "REDUCED": "Reduced"}
    for change in changes.values():  # any the model left out
        drafts.append(_draft(state, trades, f"{verbs[change.kind]} {change.name or change.symbol}", "", [change], ""))
    return {"drafts": drafts}


def _draft(
    state: State, trades: list[dict], title: str, what_changed: str, changes: list[calculate.Change], search: str
) -> Draft:
    symbols = {change.symbol for change in changes}
    everything = zip(state["calculated"].trades, trades)
    return Draft(title, what_changed, changes, search, [data for trade, data in everything if trade.symbol in symbols])


def should_search(state: State) -> str:
    if state["searches_left"] and any(draft.search for draft in state["drafts"]):
        return "search"
    return "finish" if all(draft.explanation for draft in state["drafts"]) else "explain"


def search(state: State) -> State:
    """The decisions that moved the most go first, while there are searches left."""
    left, facts = state["searches_left"], state["facts"]
    for draft in sorted(state["drafts"], key=lambda d: -sum(change.moved_pct for change in d.changes)):
        question, draft.search = draft.search, ""
        dates = _trade_dates(draft)
        if not (question and left and dates):
            continue
        left -= 1
        try:
            start = min(dates) - timedelta(days=DAYS_BEFORE_TRADE)
            articles = bigdata.search(state["news_key"], question, start, max(dates))
        except (plugins.KeyRejected, plugins.OutOfCredit) as error:
            log.warning("Bigdata.com can't be used: %s", type(error).__name__)
            left = 0
            continue
        except (plugins.RateLimited, plugins.ProviderUnavailable) as error:
            # The profile is still worth having without this news
            log.warning("A Bigdata.com search failed: %s", type(error).__name__)
            continue
        if articles:
            draft.articles |= {facts.add("S", a.headline, state["month"]): a for a in articles}
            draft.explanation = None
    return {"searches_left": left}


def _trade_dates(draft: Draft) -> list[date]:
    dates = []
    for change in draft.changes:
        for trade in change.trades:
            try:
                dates.append(date.fromisoformat(trade.date))
            except ValueError:
                pass
    return dates


def explain(state: State) -> State:
    """Each decision that has no explanation yet, or has new articles."""
    waiting = [draft for draft in state["drafts"] if not draft.explanation]
    numbers = state["facts"].numbers(state["numbers"], state["month"])
    earlier = {id(draft): _earlier(state, draft) for draft in waiting}

    def explain_one(draft: Draft) -> Explanation:
        data = {
            "decision": {"title": draft.title, "what_changed": draft.what_changed},
            "weights": [
                {"symbol": c.symbol, "name": c.name, "before": f"{c.before_pct:.1f}%", "after": f"{c.after_pct:.1f}%"}
                for c in draft.changes
            ],
            "trades": draft.trades,
            "month_numbers": numbers,
            **earlier[id(draft)],
            "news": [
                {
                    "id": id_,
                    "date": a.date,
                    "source": a.source,
                    "headline": a.headline,
                    "text": a.text[:MAX_ARTICLE_CHARACTERS],
                }
                for id_, a in draft.articles.items()
            ],
            "searches_left": state["searches_left"],
        }
        prompt = state["prompts"]["explain_portfolio_decision"]
        exchange = Exchange("PORTFOLIOS", versions(prompt), leave_out=("question",))
        return ask(state["model"], prompt.text, data, Explanation, exchange)

    with ThreadPoolExecutor() as pool:
        for draft, explanation in zip(waiting, pool.map(explain_one, waiting)):
            draft.explanation = explanation
            # One more search each, and only if there's news already that raised the question
            draft.search = explanation.another_search.strip() if draft.articles and not draft.asked_again else ""
            draft.asked_again = bool(draft.search)
    return {"drafts": state["drafts"]}


def _earlier(state: State, draft: Draft) -> dict:
    """What the user did before with the same securities."""
    facts, symbols = state["facts"], {change.symbol for change in draft.changes}
    changes = []
    for month, change in state["earlier_changes"]:
        if change.symbol in symbols:
            text = f"{change.symbol} went from {change.before_pct:.1f}% to {change.after_pct:.1f}%"
            changes.append({"id": facts.add("C", text, month), "month": month, "change": text})
    return {
        "earlier_decisions": [
            facts.decision(decision, month)
            for month, decision in state["earlier_decisions"]
            if symbols & {change.symbol for change in decision.changes}
        ],
        "earlier_changes": changes,
    }


def finish(state: State) -> State:
    return {"decisions": [_finish(draft, state["facts"]) for draft in state["drafts"]]}


def _finish(draft: Draft, facts: Facts) -> Decision:
    """Keep only the reasons that point to something real, and the news that's behind them."""
    reasons, used = [], []
    for reason in draft.explanation.reasons:
        news = [id for id in reason.evidence_ids if id in draft.articles]
        if facts.find(reason.evidence_ids) and (news or reason.kind != "NEWS"):
            reasons.append(Reason(kind=reason.kind, reason=reason.reason, confidence=reason.confidence))
            used += news
    all_dropped = draft.explanation.reasons and not reasons
    return Decision(
        title=draft.title,
        changes=[
            WeightChange(symbol=c.symbol, name=c.name, before_pct=c.before_pct, after_pct=c.after_pct)
            for c in draft.changes
        ],
        summary="The reason isn't clear." if all_dropped else draft.explanation.summary,
        reasons=reasons,
        sources=[
            Source(headline=a.headline, source=a.source, date=a.date, url=a.url)
            for a in (draft.articles[id] for id in dict.fromkeys(used))
        ],
    )


def _build():
    graph = StateGraph(State)
    for step in (group, search, explain, finish):
        graph.add_node(step.__name__, step)
    graph.add_edge(START, "group")
    for step in ("group", "search", "explain"):
        graph.add_conditional_edges(step, should_search, ["search", "explain", "finish"])
    graph.add_edge("finish", END)
    return graph.compile()


GRAPH = _build()
