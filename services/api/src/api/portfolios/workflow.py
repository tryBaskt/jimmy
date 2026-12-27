"""The LangGraph graph that turns an upload's statements into a portfolio's next profile:

    describe -> calculate -> explain_month (for each month with meaningful changes, at the same time) -> write

Code does the arithmetic and the checking, and the user's own model does the rest. Nothing is saved here.
"""

import operator
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from api.exchanges import Exchange
from api.plugins import llm_access
from api.portfolios import calculate, decisions, profiles, statement
from api.portfolios.answers import Securities, WrittenProfile, ask
from api.portfolios.facts import Facts
from api.portfolios.profiles import Decision, Holding, MonthOfProfile, Profile, SavedProfile, Trait
from api.portfolios.statement import Statement
from api.portfolios.traits import TRAITS
from api.prompts import store

# More could go over the provider's limits
MONTHS_AT_ONCE = 4


@dataclass
class Result:
    month: str  # the latest one
    months_covered: int
    profile: Profile
    prompt_versions: store.Versions


class State(TypedDict, total=False):
    model: llm_access.ResearchModel
    prompts: dict[str, store.Prompt]
    used: Annotated[list[str], operator.add]  # the prompts
    news_key: str | None
    statements: dict[str, Statement]  # by month, oldest first
    last: SavedProfile | None
    history: dict[str, MonthOfProfile]  # the months only earlier profiles have, oldest first
    about: dict[str, dict]  # what each security is
    calculated: dict[str, calculate.Month]
    numbers: dict[str, dict[str, str]]
    decisions: Annotated[list[tuple[str, list[Decision]]], operator.add]  # (month, decisions), in any order
    profile: Profile


def run(
    model: llm_access.ResearchModel, news_key: str | None, statements: list[Statement], saved: list[SavedProfile]
) -> Result:
    """`saved` is the portfolio's earlier profiles, oldest first. Raises any of the errors in
    llm_access.ERRORS."""
    # Loaded together, so that a prompt published in the middle isn't mixed in
    prompts = {
        id: store.load(id)
        for id in (
            "describe_new_holdings",
            "group_changes_into_decisions",
            "explain_portfolio_decision",
            "write_portfolio_profile",
        )
    }
    by_month: dict[str, Statement] = {}
    for one in statements:
        month = statement.month_of(one)
        # Two accounts' statements for the same month count together
        accounts = by_month[month].accounts if month in by_month else []
        by_month[month] = Statement(accounts=accounts + one.accounts)
    by_month = dict(sorted(by_month.items()))
    history = {m.month: m for m in profiles.all_months(saved) if m.month not in by_month}
    last = saved[-1] if saved else None

    state = {
        "model": model,
        "prompts": prompts,
        "news_key": news_key,
        "statements": by_month,
        "last": last,
        "history": history,
    }
    done = GRAPH.invoke(state, {"max_concurrency": MONTHS_AT_ONCE})
    versions = store.versions(*(prompt for id, prompt in prompts.items() if id in done["used"]))
    return Result(max(by_month | history), len(by_month | history), done["profile"], versions)


def describe(state: State) -> State:
    """What each security is. The answers are carried from one profile to the next."""
    last = state["last"]
    about = {holding.symbol: holding.about for holding in last.profile.holdings if holding.about} if last else {}
    names = {
        statement.key(row): row.name
        for one in state["statements"].values()
        for account in one.accounts
        for row in [*account.positions, *(row for row in account.activity if row.securities != "NONE")]
    }
    new = [{"symbol": symbol, "name": name} for symbol, name in names.items() if symbol and symbol not in about]
    if new:
        prompt = state["prompts"]["describe_new_holdings"]
        exchange = Exchange("PORTFOLIOS", store.versions(prompt))
        answer = ask(state["model"], prompt.text, {"securities": new}, Securities, exchange)
        about |= {s.symbol.strip().upper(): s.model_dump(exclude={"symbol"}) for s in answer.securities if s.known}
    return {"about": about, "used": ["describe_new_holdings"] if new else []}


def calculate_months(state: State) -> State:
    last = state["last"]
    # What each holding's weight was at the end of a month, to work out what made or lost money in the next one
    weights = {last.report_month: {h.symbol: h.weight_pct for h in last.profile.holdings}} if last else {}
    calculated, numbers = {}, {}
    for month, one in state["statements"].items():
        calculated[month] = calculate.month(one)
        numbers[month] = calculate.numbers(calculated[month], state["about"], weights.get(_month_before(month)))
        weights[month] = {h.symbol: h.after_pct for h in calculated[month].holdings}
    return {"calculated": calculated, "numbers": numbers}


def _month_before(month: str) -> str:
    return f"{date.fromisoformat(f'{month}-01') - timedelta(days=1):%Y-%m}"


def each_month(state: State) -> list[Send] | str:
    changes = {month: calculated.changes for month, calculated in state["calculated"].items()}
    return [
        Send(
            "explain_month",
            {
                "model": state["model"],
                "prompts": state["prompts"],
                "news_key": state["news_key"],
                "month": month,
                "calculated": state["calculated"][month],
                "numbers": state["numbers"][month],
                "about": state["about"],
                "earlier_decisions": [
                    (m.month, d) for m in state["history"].values() if m.month < month for d in m.decisions
                ],
                "earlier_changes": [(m, change) for m in changes if m < month for change in changes[m]],
            },
        )
        for month in changes
        if changes[month]
    ] or "write"


def explain_month(state: decisions.State) -> State:
    return {
        "decisions": [(state["month"], decisions.run(state))],
        "used": ["group_changes_into_decisions", "explain_portfolio_decision"],
    }


def write(state: State) -> State:
    facts, about, last, history = Facts(), state["about"], state["last"], state["history"]
    decided = dict(state["decisions"])
    months = [
        MonthOfProfile(month=month, numbers=state["numbers"][month], decisions=decided.get(month, []))
        for month in state["statements"]
    ]
    newest = months[-1].month
    if last and last.report_month > newest:  # the upload only has older months
        newest, holdings = last.report_month, last.profile.holdings
        pages = {}
    else:
        found = state["calculated"][newest].holdings
        holdings = [
            Holding(symbol=h.symbol, name=h.name, weight_pct=h.after_pct, about=about.get(h.symbol, {})) for h in found
        ]
        pages = {h.symbol: h.page for h in found}

    def with_ids(month: MonthOfProfile) -> dict:
        return {
            "month": month.month,
            "numbers": facts.numbers(month.numbers, month.month),
            "decisions": [facts.decision(decision, month.month) for decision in month.decisions],
        }

    data = {
        "latest_month": newest,
        "holdings": [
            {
                "id": facts.add(
                    "P", f"{h.name or h.symbol}, {h.weight_pct:.1f}% of the portfolio", newest, pages.get(h.symbol)
                ),
                "symbol": h.symbol,
                "name": h.name,
                "weight": f"{h.weight_pct:.1f}%",
                "about": h.about or "unknown",
            }
            for h in holdings
        ],
        "new_months": [
            with_ids(month) | {"trades": facts.trades(state["calculated"][month.month].trades, month.month)}
            for month in months
        ],
        "history": [with_ids(month) for month in history.values()],
        "last_profile": last
        and {
            "month": last.report_month,
            "summary": last.profile.summary,
            "traits": {name: trait.model_dump(exclude={"evidence"}) for name, trait in last.profile.traits.items()},
        },
    }
    lines = "\n".join(f"- {name}: {meaning}" for name, meaning in TRAITS.items())
    prompt = state["prompts"]["write_portfolio_profile"]
    exchange = Exchange("PORTFOLIOS", store.versions(prompt), leave_out=("question",))
    written = ask(state["model"], prompt.fill(traits=lines), data, WrittenProfile, exchange)
    traits = _check_traits(written, facts, has_last=bool(last))
    profile = Profile(summary=written.summary, traits=traits, holdings=holdings, months=months)
    return {"profile": profile, "used": ["write_portfolio_profile"]}


def _check_traits(written: WrittenProfile, facts: Facts, has_last: bool) -> dict[str, Trait]:
    """All the traits, in order. A finding that points to nothing real is dropped."""
    answers = {answer.trait: answer for answer in written.traits}
    traits = {}
    for name in TRAITS:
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


def _build():
    graph = StateGraph(State)
    graph.add_node("describe", describe)
    graph.add_node("calculate", calculate_months)
    graph.add_node("explain_month", explain_month)
    graph.add_node("write", write)
    graph.add_edge(START, "describe")
    graph.add_edge("describe", "calculate")
    graph.add_conditional_edges("calculate", each_month, ["explain_month", "write"])
    graph.add_edge("explain_month", "write")
    graph.add_edge("write", END)
    return graph.compile()


GRAPH = _build()
