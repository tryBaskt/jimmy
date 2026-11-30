"""Checks a written profile against its evidence before it is saved."""

import re

from .sections import CLAIM_SECTIONS


def validate(profile: dict, evidence_ids: set[str], symbols: set[str]) -> list[str]:
    """Returns a list of problems; empty means the profile can be saved."""
    problems: list[str] = []
    if not (profile.get("summary") or "").strip():
        problems.append("The summary is empty.")
    for spec in CLAIM_SECTIONS:
        claims = profile.get(spec.name) or []
        if not claims:
            problems.append(f"Section '{spec.name}' has no claims.")
        for claim in claims:
            refs = claim.get("evidence") or []
            if not refs:
                problems.append(f"Claim without evidence in '{spec.name}': {claim.get('text', '')[:80]}")
            unknown = [r for r in refs if r not in evidence_ids]
            if unknown:
                problems.append(f"Claim in '{spec.name}' cites unknown evidence {unknown}.")
    interests = profile.get("research_interests") or {}
    for group, items in interests.items():
        for item in items or []:
            words = set(re.findall(r"[A-Z][A-Z.]{0,5}", item))
            leaked = words & symbols
            if leaked:
                problems.append(f"Research interest '{item}' in '{group}' names a holding ({', '.join(leaked)}).")
    return problems
