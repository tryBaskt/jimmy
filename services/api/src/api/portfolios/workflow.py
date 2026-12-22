"""The LangGraph graph that turns one statement into a portfolio's next profile.

    read -> read_again (if it doesn't add up) -> describe -> calculate
         -> group -> search -> explain (only with meaningful changes; it can ask for one more search) -> write

Code does the arithmetic and the checking, and the user's own model does the reading and writing. Nothing is saved here.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from api import pdf
from api.plugins import llm_access
from api.portfolios import calculate, prompts, statement
from api.portfolios.answers import Explanation, Plan, Securities, WrittenProfile, ask
from api.portfolios.profiles import (
    Decision,
    Evidence,
    Holding,
    Profile,
    Reason,
    SavedProfile,
    Source,
    Trait,
    WeightChange,
)
from jimmy_common import plugins
from jimmy_common.plugins import bigdata

log = logging.getLogger(__name__)

# Searches cost the user money
MAX_SEARCHES = 3
DAYS_BEFORE_TRADE = 14
MAX_ARTICLE_CHARACTERS = 3_000

# A statement can have hundreds of rows, and each one is copied out
READING = {"max_tokens": 40_000, "timeout": 420, "retries": 0}


@dataclass
class Facts:
    """Everything a model may point to as evidence, by ID."""

    items: dict[str, Evidence] = field(default_factory=dict)

    def add(self, letter: str, text: str, month: str, page: int | None = None) -> str:
        id = f"{letter}{len(self.items) + 1}"
        self.items[id] = Evidence(text=text, month=month, page=page)
        return id

    def find(self, ids: list[str]) -> list[Evidence]:
        return [self.items[id] for id in dict.fromkeys(ids) if id in self.items]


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


@dataclass
class Result:
    month: str
    months_covered: int
    problems: list[str]
    profile: Profile


class State(TypedDict, total=False):
    model: llm_access.ResearchModel
    news_key: str | None
    file: bytes
    history: list[SavedProfile]  # oldest first
    statement: statement.Statement
    problems: list[str]
    month: str
    about: dict[str, dict]  # what each security is
    calculated: calculate.Month
    numbers: dict[str, str]
    facts: Facts
    numbers_with_ids: list[dict]
    trades_with_ids: list[dict]
    drafts: list[Draft]
    searches_left: int
    profile: Profile


def run(
    model: llm_access.ResearchModel, news_key: str | None, file: bytes, history: list[SavedProfile]
) -> Result | None:
    """None if the file isn't a statement. Raises any of the errors in jimmy_common/plugins/errors.py."""
    state = GRAPH.invoke({"model": model, "news_key": news_key, "file": pdf.copy_to_send(file), "history": history})
    if "profile" not in state:
        return None
    return Result(state["month"], len(state["history"]) + 1, state["problems"], state["profile"])


# --- Reading ---


def read(state: State) -> State:
    found = ask(state["model"], prompts.READ, {}, statement.Statement, pdf=state["file"], **READING)
    return {"statement": found, "problems": statement.find_problems(found)}


def read_again(state: State) -> State:
    data = {"first_reading": state["statement"].model_dump(), "problems": state["problems"]}
    found = ask(state["model"], prompts.READ_AGAIN, data, statement.Statement, pdf=state["file"], **READING)
    problems = statement.find_problems(found)
    if not found.accounts or len(problems) > len(state["problems"]):
        return {}
    return {"statement": found, "problems": problems}


def after_read(state: State) -> str:
    if not state["statement"].accounts or not statement.month_of(state["statement"]):
        return END
    return "read_again" if state["problems"] else "describe"


# --- Calculating ---


def describe(state: State) -> State:
    """What each security is. The answers are carried from one profile to the next."""
    month = statement.month_of(state["statement"])
    # Statements can be uploaded out of order, so only what came before this month counts
    history = [saved for saved in state["history"] if saved.report_month < month]
    about = {holding.symbol: holding.about for saved in history for holding in saved.profile.holdings}
    names = {
        statement.key(row): row.name
        for account in state["statement"].accounts
        for row in [*account.positions, *(row for row in account.activity if row.securities != "NONE")]
    }
    new = [{"symbol": symbol, "name": name} for symbol, name in names.items() if symbol and symbol not in about]
    if new:
        answer = ask(state["model"], prompts.DESCRIBE, {"securities": new}, Securities)
        about |= {s.symbol.strip().upper(): s.model_dump(exclude={"symbol"}) for s in answer.securities if s.known}
    return {"month": month, "history": history, "about": about}


def calculate_month(state: State) -> State:
    month, history, facts = state["month"], state["history"], Facts()
    calculated = calculate.month(state["statement"])
    last = history[-1] if history else None
    is_next_month = bool(last) and last.report_month == _month_before(month)
    numbers = calculate.numbers(calculated, state["about"], last, is_next_month)
    return {
        "calculated": calculated,
        "numbers": numbers,
        "facts": facts,
        "numbers_with_ids": _numbers_with_ids(facts, numbers, month),
        "trades_with_ids": [
            {
                "id": facts.add("T", f"{t.action} {t.name or t.symbol}, {t.weight_pct:.1f}%", month, t.page),
                "date": t.date,
                "what": f"{t.action} {t.symbol}",
                "price": t.price,
                "share_of_portfolio": f"{t.weight_pct:.1f}%",
            }
            for t in calculated.trades
        ],
        "searches_left": MAX_SEARCHES if state["news_key"] else 0,
        "drafts": [],
    }


def after_calculate(state: State) -> str:
    return "group" if state["calculated"].changes else "write"


# --- Decisions ---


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
    instructions = prompts.GROUP.replace("{searches_left}", str(state["searches_left"]))
    plan = ask(state["model"], instructions, {"changes": data}, Plan)

    drafts = []
    for planned in plan.decisions:
        ids = [id for id in dict.fromkeys(planned.change_ids) if id in changes]
        if ids:
            theirs = [changes.pop(id) for id in ids]  # so that no change is in two decisions
            drafts.append(_draft(state, planned.title, planned.what_changed, theirs, planned.search.strip()))
    verbs = {"NEW": "Bought", "EXIT": "Sold all of", "ADDED": "Added to", "REDUCED": "Reduced"}
    for change in changes.values():  # any the model left out
        drafts.append(_draft(state, f"{verbs[change.kind]} {change.name or change.symbol}", "", [change], ""))
    return {"drafts": drafts}


def _draft(state: State, title: str, what_changed: str, changes: list[calculate.Change], search: str) -> Draft:
    symbols = {change.symbol for change in changes}
    everything = zip(state["calculated"].trades, state["trades_with_ids"])
    return Draft(title, what_changed, changes, search, [data for trade, data in everything if trade.symbol in symbols])


def should_search(state: State) -> str:
    if state["searches_left"] and any(draft.search for draft in state["drafts"]):
        return "search"
    return "write" if all(draft.explanation for draft in state["drafts"]) else "explain"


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
    earlier = {id(draft): _earlier_decisions(state, draft) for draft in waiting}

    def explain_one(draft: Draft) -> Explanation:
        data = {
            "decision": {"title": draft.title, "what_changed": draft.what_changed},
            "weights": [
                {"symbol": c.symbol, "name": c.name, "before": f"{c.before_pct:.1f}%", "after": f"{c.after_pct:.1f}%"}
                for c in draft.changes
            ],
            "trades": draft.trades,
            "month_numbers": state["numbers_with_ids"],
            "earlier_decisions": earlier[id(draft)],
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
        return ask(state["model"], prompts.EXPLAIN, data, Explanation)

    with ThreadPoolExecutor() as pool:
        for draft, explanation in zip(waiting, pool.map(explain_one, waiting)):
            draft.explanation = explanation
            # One more search each, and only if there's news already that raised the question
            draft.search = explanation.another_search.strip() if draft.articles and not draft.asked_again else ""
            draft.asked_again = bool(draft.search)
    return {"drafts": state["drafts"]}


def _earlier_decisions(state: State, draft: Draft) -> list[dict]:
    symbols = {change.symbol for change in draft.changes}
    return [
        _decision_with_id(state["facts"], decision, saved.report_month)
        for saved in state["history"]
        for decision in saved.profile.decisions
        if symbols & {change.symbol for change in decision.changes}
    ]


# --- The profile ---


def write(state: State) -> State:
    month, facts, about = state["month"], state["facts"], state["about"]
    decisions = [_finish(draft, facts) for draft in state["drafts"]]
    data = {
        "month": month,
        "holdings": [
            {
                "id": facts.add("P", f"{h.name or h.symbol}, {h.after_pct:.1f}% of the portfolio", month, h.page),
                "symbol": h.symbol,
                "name": h.name,
                "weight": f"{h.after_pct:.1f}%",
                "about": about.get(h.symbol, "unknown"),
            }
            for h in state["calculated"].holdings
        ],
        "numbers": state["numbers_with_ids"],
        "trades": state["trades_with_ids"],
        "decisions": [_decision_with_id(facts, decision, month) for decision in decisions],
        "history": [
            {
                "month": saved.report_month,
                "numbers": _numbers_with_ids(facts, saved.profile.numbers, saved.report_month),
                "decisions": [_decision_with_id(facts, d, saved.report_month) for d in saved.profile.decisions],
            }
            for saved in state["history"]
        ],
        "last_profile": None,
    }
    if state["history"]:
        last = state["history"][-1]
        data["last_profile"] = {
            "month": last.report_month,
            "summary": last.profile.summary,
            "traits": {name: trait.model_dump(exclude={"evidence"}) for name, trait in last.profile.traits.items()},
        }
    written = ask(state["model"], prompts.WRITE_PROFILE, data, WrittenProfile)
    return {
        "profile": Profile(
            summary=written.summary,
            traits=_check_traits(written, facts, has_last=bool(state["history"])),
            holdings=[
                Holding(symbol=h.symbol, name=h.name, weight_pct=h.after_pct, about=about.get(h.symbol, {}))
                for h in state["calculated"].holdings
            ],
            numbers=state["numbers"],
            decisions=decisions,
        )
    }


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


def _check_traits(written: WrittenProfile, facts: Facts, has_last: bool) -> dict[str, Trait]:
    """All the traits, in order. A finding that points to nothing real is dropped."""
    answers = {answer.trait: answer for answer in written.traits}
    traits = {}
    for name in prompts.TRAITS:
        answer = answers.get(name)
        evidence = facts.find(answer.evidence_ids) if answer else []
        if not answer or (answer.status in ("SHOWN", "INFERRED") and not evidence):
            traits[name] = Trait(status="NOT_AVAILABLE", finding="", confidence="LOW", evidence=[], change=None)
            continue
        traits[name] = Trait(
            status=answer.status,
            finding=answer.finding,
            confidence=answer.confidence,
            evidence=evidence,
            change=(answer.change.strip() or None) if has_last else None,
        )
    return traits


def _numbers_with_ids(facts: Facts, numbers: dict[str, str], month: str) -> list[dict]:
    return [{"id": facts.add("N", f"{name}: {value}", month), name: value} for name, value in numbers.items()]


def _decision_with_id(facts: Facts, decision: Decision, month: str) -> dict:
    data = {"id": facts.add("D", decision.title, month), "month": month}
    return data | decision.model_dump(exclude={"sources"})


def _month_before(month: str) -> str:
    return f"{date.fromisoformat(f'{month}-01') - timedelta(days=1):%Y-%m}"


def _build():
    graph = StateGraph(State)
    for name, step in {
        "read": read,
        "read_again": read_again,
        "describe": describe,
        "calculate": calculate_month,
        "group": group,
        "search": search,
        "explain": explain,
        "write": write,
    }.items():
        graph.add_node(name, step)
    graph.add_edge(START, "read")
    graph.add_conditional_edges("read", after_read, ["read_again", "describe", END])
    graph.add_edge("read_again", "describe")
    graph.add_edge("describe", "calculate")
    graph.add_conditional_edges("calculate", after_calculate, ["group", "write"])
    for step in ("group", "search", "explain"):
        graph.add_conditional_edges(step, should_search, ["search", "explain", "write"])
    graph.add_edge("write", END)
    return graph.compile()


GRAPH = _build()
