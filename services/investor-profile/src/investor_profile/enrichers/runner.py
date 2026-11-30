"""
Runs every enricher: in dependency order, in parallel within an enricher, reusing stored results whose
inputs have not changed (same version and fingerprint).
"""

import hashlib
import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .base import Context, Enricher, Level, Subject

log = logging.getLogger(__name__)

LEVEL_ORDER = {Level.TRADE: 0, Level.POSITION: 1, Level.PORTFOLIO: 2}


@dataclass
class Stored:
    version: str
    fingerprint: str
    data: dict
    summary: str | None


SaveFn = Callable[..., None]


def _hash(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, default=str, sort_keys=True).encode()).hexdigest()[:24]


def _order(enrichers: list[Enricher]) -> list[Enricher]:
    """Topological order by depends_on, keeping trade → position → portfolio where there is a choice."""
    by_name = {e.name: e for e in enrichers}
    for e in enrichers:
        missing = [d for d in e.depends_on if d not in by_name]
        if missing:
            raise ValueError(f"Enricher {e.name!r} depends on unknown {missing}.")
    ordered: list[Enricher] = []
    visiting: set[str] = set()

    def visit(e: Enricher) -> None:
        if e in ordered:
            return
        if e.name in visiting:
            raise ValueError(f"Dependency cycle at enricher {e.name!r}.")
        visiting.add(e.name)
        for dep in sorted(e.depends_on, key=lambda d: LEVEL_ORDER[by_name[d].level]):
            visit(by_name[dep])
        visiting.discard(e.name)
        ordered.append(e)

    for e in sorted(enrichers, key=lambda e: (LEVEL_ORDER[e.level], e.name)):
        visit(e)
    return ordered


def _subjects(level: Level, ctx: Context) -> list[Subject]:
    if level is Level.TRADE:
        return list(ctx.portfolio.trades)
    if level is Level.POSITION:
        return list(ctx.portfolio.positions)
    return [ctx.portfolio]


def _subject_repr(subject: Subject) -> object:
    return subject.model_dump(mode="json")


def run_enrichers(
    enrichers: list[Enricher],
    ctx: Context,
    stored: dict[tuple[str, str, str], Stored],
    save: SaveFn,
    max_workers: int = 8,
) -> dict[tuple[str, str], str]:
    """
    Runs all enrichers and returns {(enricher, subject_id): summary} for every summary produced or reused.
    `stored` holds earlier results keyed by (enricher, subject_type, subject_id); `save` persists new ones.
    """
    summaries: dict[tuple[str, str], str] = {}
    fingerprints: dict[tuple[str, str], str] = {}

    for enricher in _order(enrichers):
        subjects = enricher.select(_subjects(enricher.level, ctx), ctx)
        deps_all = {d: _hash(sorted(fingerprints.get((d, sid), "") for (n, sid) in fingerprints if n == d))
                    for d in enricher.depends_on}  # fmt: skip

        def fingerprint(subject: Subject, enricher: Enricher = enricher, deps_all: dict = deps_all) -> str:
            deps = [fingerprints.get((d, subject.id)) or deps_all[d] for d in enricher.depends_on]
            return _hash(_subject_repr(subject), deps, enricher.fingerprint_extra(subject, ctx))

        todo: list[tuple[Subject, str]] = []
        for subject in subjects:
            fp = fingerprint(subject)
            fingerprints[(enricher.name, subject.id)] = fp
            previous = stored.get((enricher.name, enricher.level.value, subject.id))
            if previous and previous.version == enricher.version and previous.fingerprint == fp:
                ctx.results.put(enricher.name, subject.id, previous.data)
                if previous.summary:
                    summaries[(enricher.name, subject.id)] = previous.summary
            else:
                todo.append((subject, fp))

        if not todo:
            continue
        if enricher.level is Level.TRADE and len(todo) > 1:
            ctx.report(f"{enricher.name}: {len(todo)} trades")

        def work(item: tuple[Subject, str], enricher: Enricher = enricher) -> tuple[Subject, str, dict]:
            subject, fp = item
            try:
                data = enricher.run(subject, ctx).model_dump(mode="json")
            except Exception as error:  # noqa: BLE001 - one bad subject must not fail the run
                log.exception("Enricher %s failed on %s", enricher.name, subject.id)
                data = {"error": str(error)[:300]}
            return subject, fp, data

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            done = list(pool.map(work, todo))

        for subject, _fp, data in done:
            ctx.results.put(enricher.name, subject.id, data)
        for subject, fp, data in done:
            if "error" in data:  # not stored, so the next run tries again
                continue
            summary = enricher.summarize(subject, data, ctx)
            if summary:
                summaries[(enricher.name, subject.id)] = summary
            save(
                enricher=enricher.name,
                version=enricher.version,
                subject_type=enricher.level.value,
                subject_id=subject.id,
                fingerprint=fp,
                data=data,
                summary=summary,
            )
    return summaries
