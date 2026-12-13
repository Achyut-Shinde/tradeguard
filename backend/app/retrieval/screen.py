"""Rules-only screening: deal → match → ownership walk → 50% rule → evidence. No LLM involved.

Three steps (also used one-by-one as LangGraph nodes in app/workflows/screening_graph.py):
    step_match     find candidate records for the typed supplier name
    step_rules     walk each candidate's owners and apply the 50% rule; keep the worst case
    step_evidence  attach entity details, listings, ownership record IDs
"""
from __future__ import annotations

import time

from app.core.config import get_settings
from app.retrieval.entity_match import TIE_MARGIN, match_supplier
from app.retrieval.evidence import entity_briefs, link_evidence, listings_for, trade_alerts
from app.retrieval.ownership import supplier_facts
from app.rules.verdict import MIN_MATCH, WEAK_MATCH, evaluate, no_record_verdict
from app.schemas.deal import Deal, MatchCandidate, ScreeningResult
from app.schemas.verdict import Reason, Verdict

SEVERITY = {"BLOCKED": 2, "REVIEW": 1, "CLEAR": 0}


def _tied(candidates: list[MatchCandidate]) -> list[MatchCandidate]:
    """Strong candidates that score the same as the best one (several records share the name)."""
    if not candidates or candidates[0].confidence < WEAK_MATCH or candidates[0].matched_on == "identifier":
        return candidates[:1]
    best = candidates[0].confidence
    return [c for c in candidates if c.confidence >= best - TIE_MARGIN]


def step_match(deal: Deal, entity_id: str | None = None) -> tuple[list[MatchCandidate], list[MatchCandidate]]:
    """Returns (all candidates, the ones to screen). `entity_id` = officer already picked the record."""
    candidates = match_supplier(deal.supplier_name, deal.supplier_country, deal.supplier_identifier)
    if entity_id:
        chosen = next((c for c in candidates if c.id == entity_id), None)
        if chosen is None:   # officer picked a record the name search didn't return: load it directly
            brief = entity_briefs([entity_id]).get(entity_id)
            chosen = MatchCandidate(id=entity_id, name=brief.name if brief else "", schema=brief.schema_ if brief else "",
                                    countries=brief.countries if brief else [],
                                    is_sanctioned=brief.is_sanctioned if brief else False,
                                    confidence=1.0, matched_on="officer")
        return candidates, [chosen]
    return candidates, _tied(candidates)


def step_rules(options: list[MatchCandidate], alerts: list[str]) -> tuple[MatchCandidate | None, Verdict, list[dict]]:
    """Run the rules for every option; keep the most severe (worst case)."""
    settings = get_settings()
    nearest = options[0].name if options else ""
    options = [o for o in options if o.confidence >= MIN_MATCH]
    if not options:
        return None, no_record_verdict(alerts, settings.data_snapshot_date, nearest), []
    runs = []
    for option in options:
        facts, links = supplier_facts(option.id, settings.ownership_max_depth, option.confidence, alerts)
        runs.append((option, evaluate(facts, settings.ownership_max_depth, settings.data_snapshot_date), links))
    chosen, verdict, links = max(runs, key=lambda r: (SEVERITY[r[1].verdict], r[1].risk_score))
    if len(runs) > 1:
        verdict.reasons.append(Reason(
            code="ambiguous_name",
            text=f"{len(runs)} records share this name; the most severe result is shown. "
                 "Provide a registration number to confirm the supplier."))
        if verdict.verdict == "CLEAR":
            verdict.verdict, verdict.risk_score = "REVIEW", 40
    return chosen, verdict, links


def step_evidence(result: ScreeningResult, links: list[dict]) -> ScreeningResult:
    verdict = result.verdict
    if result.matched is None:
        return result
    ids = {result.matched.id} | {c.owner_id for c in verdict.chain} | {c.asset_id for c in verdict.chain}
    result.entities = entity_briefs(sorted(ids))
    result.listings = listings_for([i for i, e in result.entities.items() if e.is_sanctioned])
    result.link_evidence = link_evidence(links, {(c.owner_id, c.asset_id) for c in verdict.chain})
    return result


def screen(deal: Deal, entity_id: str | None = None) -> ScreeningResult:
    """Screen one deal end to end (rules only). Pass `entity_id` to skip name matching."""
    started = time.monotonic()
    result = ScreeningResult(deal=deal, trade_alerts=trade_alerts(deal.hs_code))
    result.candidates, options = step_match(deal, entity_id)
    result.matched, result.verdict, links = step_rules(options, result.trade_alerts)
    step_evidence(result, links)
    result.seconds = round(time.monotonic() - started, 3)
    return result
