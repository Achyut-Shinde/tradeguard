"""Code checks on drafted findings (the 'quality inspector' that does not trust the LLM).

A finding fails if it cites an ID that is not in the retrieved facts, or states a percentage that
the rules engine / data did not produce. Failing findings are retried, then withheld.
"""
from __future__ import annotations

import re

from app.schemas.deal import ScreeningResult

PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def allowed_ids(result: ScreeningResult, patterns: list[dict]) -> set[str]:
    ids = set(result.deal.field_refs())
    ids |= set(result.entities)
    if result.matched:
        ids.add(result.matched.id)
    ids |= {l.listing_id for l in result.listings}
    ids |= {r for e in result.link_evidence for r in e.record_ids}
    ids |= {p["id"] for p in patterns}
    if result.verdict:
        ids |= {c.owner_id for c in result.verdict.chain} | {c.asset_id for c in result.verdict.chain}
    return ids


def _num(value: float) -> str:
    return f"{round(float(value), 2):g}"


def allowed_numbers(result: ScreeningResult) -> set[str]:
    """Every percentage a finding may quote: link shares, blocked shares, the threshold."""
    numbers = {"50", "100"}
    verdict = result.verdict
    if verdict:
        numbers |= {_num(verdict.blocked_share_low), _num(verdict.blocked_share_high)}
        for c in verdict.chain:
            numbers |= {_num(v) for v in (c.pct_low, c.pct_high) if v is not None}
        for reason in verdict.reasons:   # texts written by the rules engine (trusted)
            numbers |= {_num(float(n)) for n in PERCENT.findall(reason.text)}
    for e in result.link_evidence:
        numbers |= {_num(float(n)) for n in re.findall(r"\d+(?:\.\d+)?", e.pct_raw)}
    for c in result.candidates:          # name-match confidence, e.g. "75%"
        numbers.add(_num(c.confidence * 100))
    return numbers


def validate_findings(findings: list[dict], ids: set[str], numbers: set[str]) -> dict[str, list[str]]:
    """Issues per finding ID (empty dict = all good)."""
    issues: dict[str, list[str]] = {}
    seen = set()
    for f in findings:
        problems = []
        if f["id"] in seen:
            problems.append("duplicate finding ID")
        seen.add(f["id"])
        unknown = [i for i in f.get("evidence_ids", []) if i not in ids]
        if unknown:
            problems.append(f"cites IDs not in the facts: {', '.join(unknown[:5])}")
        if not f.get("evidence_ids"):
            problems.append("no evidence IDs")
        for number in PERCENT.findall(f.get("explanation", "") + " " + f.get("title", "")):
            if _num(float(number)) not in numbers:
                problems.append(f"states {number}% which is not in the facts")
        if problems:
            issues[f["id"]] = problems
    return issues


def narrative_text(narrative: dict | None) -> str:
    if not narrative:
        return ""
    parts = [narrative.get(key) or "" for key in ("executive_summary", "supplier_profile", "verdict_rationale",
                                                  "ownership_explanation", "sanctions_exposure", "risk_assessment",
                                                  "conclusion")]
    for key in ("risk_drivers", "mitigating_points", "recommended_actions", "data_limitations"):
        parts += narrative.get(key, [])
    return " ".join(parts)


def validate_narrative(narrative: dict | None, numbers: set[str]) -> list[str]:
    """Percentages in the report narrative must also come from the facts."""
    return [f"narrative states {n}% which is not in the facts"
            for n in sorted(set(PERCENT.findall(narrative_text(narrative)))) if _num(float(n)) not in numbers]
