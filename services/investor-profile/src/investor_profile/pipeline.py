"""
The investor profile pipeline as a LangGraph graph:

    parse -> classify -> enrich -> write_profile

Each node reads what it needs from Postgres and writes its results back, so the graph state stays small.
LangGraph checkpoints after every node (Postgres), so a crashed worker resumes at the step that failed.
"""

import hashlib
from datetime import date
from typing import TypedDict

from jimmy_core.providers.bigdata import BigdataProvider
from jimmy_core.providers.yahoo import YahooProvider
from jimmy_core.storage import get_document
from langgraph.graph import END, START, StateGraph

from . import repository
from .classify import classify_unknown, clean_history, new_rows
from .enrichers import Context, all_enrichers, run_enrichers
from .enrichers.runner import Stored
from .models import Portfolio
from .parsers import parse_document
from .positions import build_lots, build_positions
from .profile.validator import validate
from .profile.writer import write_profile
from .progress import Progress


class RunState(TypedDict, total=False):
    run_id: str
    user_id: str
    summary_count: int


def _progress(state: RunState) -> Progress:
    return Progress(state["run_id"])


def parse(state: RunState) -> RunState:
    progress = _progress(state)
    progress.step("parsing", "Reading your documents")
    existing = repository.user_transactions(state["user_id"])
    for doc in repository.run_documents(state["run_id"]):
        data = get_document(doc["s3_key"])
        progress.event(f"Reading {doc['filename']}")
        parsed = parse_document(doc["filename"], data, str(doc["id"]))
        fresh = new_rows(existing, parsed.transactions)
        repository.insert_transactions(state["user_id"], fresh)
        repository.update_document(
            str(doc["id"]),
            parser=parsed.parser,
            sha256=hashlib.sha256(data).hexdigest(),
            period_start=parsed.period_start,
            period_end=parsed.period_end,
        )
        existing += fresh
        skipped = len(parsed.transactions) - len(fresh)
        message = f"Read {len(parsed.transactions)} rows from {doc['filename']}"
        progress.event(message + (f" ({skipped} already on file)" if skipped else ""))
        progress.event("Removed account numbers")
    return {}


def classify(state: RunState) -> RunState:
    progress = _progress(state)
    progress.step("classifying", "Labelling transactions")
    transactions = repository.user_transactions(state["user_id"])
    relabelled = classify_unknown(transactions)
    changed = [t for t, before in zip(relabelled, transactions, strict=True) if t.kind != before.kind]
    if changed:
        repository.update_kinds(changed)
    history = clean_history(relabelled)
    cancelled = len(relabelled) - len(history)
    progress.event(
        f"Labelled {len(history)} transactions" + (f", removed {cancelled // 2} cancelled orders" if cancelled else "")
    )
    lots = build_lots(history)
    repository.replace_lots(state["user_id"], lots)
    symbols = {lot.symbol for lot in lots}
    progress.event(f"Matched sells to buys across {len(symbols)} stocks and funds")
    return {}


def enrich(state: RunState) -> RunState:
    progress = _progress(state)
    progress.step("enriching", "Looking at prices, earnings and news around your trades")
    user_id, run_id = state["user_id"], state["run_id"]
    history = clean_history(repository.user_transactions(user_id))
    lots = repository.user_lots(user_id)
    portfolio = Portfolio(transactions=history, positions=build_positions(history, lots))
    bigdata = BigdataProvider()
    ctx = Context(
        portfolio=portfolio,
        prices=YahooProvider(),
        news=bigdata,
        events=bigdata,
        as_of=date.today(),
        report=progress.event,
    )
    stored = {
        key: Stored(version=row["version"], fingerprint=row["fingerprint"], data=row["data"], summary=row["summary"])
        for key, row in repository.user_enrichments(user_id).items()
    }

    def save(**kwargs: object) -> None:
        repository.save_enrichment(user_id, run_id, **kwargs)  # type: ignore[arg-type]

    progress.event(f"Enriching {len(portfolio.trades)} trades")
    summaries = run_enrichers(all_enrichers(), ctx, stored, save)
    key_trades = sum(1 for (name, _) in summaries if name == "news_trigger")
    progress.event(f"Explained {key_trades} key trades")
    return {"summary_count": len(summaries)}


def write(state: RunState) -> RunState:
    progress = _progress(state)
    progress.step("writing_profile", "Writing your profile")
    user_id, run_id = state["user_id"], state["run_id"]
    rows = repository.user_enrichments(user_id)
    lines = sorted(
        (row["subject_type"] != "portfolio", row["enricher"], row["subject_id"], row["summary"])
        for row in rows.values()
        if row["summary"]
    )
    evidence = [
        {"id": f"E{i}", "enricher": enricher, "subject": subject, "text": text}
        for i, (_, enricher, subject, text) in enumerate(lines, start=1)
    ]
    if not evidence:
        raise RuntimeError("No evidence was produced from the documents; cannot write a profile.")
    ids = {e["id"] for e in evidence}
    symbols = {t.symbol for t in repository.user_transactions(user_id) if t.symbol}

    profile = write_profile(evidence)
    problems = validate(profile, ids, symbols)
    if problems:
        progress.event("Checking every claim against the evidence")
        profile = write_profile(evidence, feedback=problems)
        problems = validate(profile, ids, symbols)
        if problems:
            raise RuntimeError("Profile failed validation: " + "; ".join(problems[:5]))
    repository.save_profile(user_id, run_id, profile, evidence)
    progress.step("succeeded", "Your profile is ready")
    return {}


def build_graph() -> StateGraph:
    graph = StateGraph(RunState)
    graph.add_node("parse", parse)
    graph.add_node("classify", classify)
    graph.add_node("enrich", enrich)
    graph.add_node("write_profile", write)
    graph.add_edge(START, "parse")
    graph.add_edge("parse", "classify")
    graph.add_edge("classify", "enrich")
    graph.add_edge("enrich", "write_profile")
    graph.add_edge("write_profile", END)
    return graph
