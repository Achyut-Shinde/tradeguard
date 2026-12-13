"""The screening agent (LangGraph). One deal in → verdict, findings, officer decision, saved report out.

    START → match_supplier → apply_rules → gather_context → draft_findings → critic → validate
          → (retry draft_findings, max MAX_AGENT_RETRIES) → finalize → officer_review (PAUSE) → save_report → END

Rules decide the verdict (apply_rules). The LLM only drafts findings and critiques them; code checks
every ID and percentage (validate). officer_review uses interrupt(): the run waits in the SQLite
checkpoint until resumed with Command(resume={"action": "approve"|"override", ...}).
Without an OpenAI key, draft_findings uses fixed templates and critic is skipped.
"""
from __future__ import annotations

import time
import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.checks.validators import allowed_ids, allowed_numbers, validate_findings, validate_narrative
from app.core.config import get_settings
from app.core.llm import get_chat_model, get_embeddings, llm_available
from app.exports.report import save_all
from app.indexing.past_cases import find_patterns, similar_patterns
from app.indexing.text_to_graph import suggested_links_for
from app.retrieval.evidence import trade_alerts
from app.retrieval.screen import step_evidence, step_match, step_rules
from app.schemas.deal import Deal, ScreeningResult
from app.schemas.findings import OfficerDecision
from app.workflows import drafting
from app.workflows.checkpoint import get_checkpointer


class ScreeningState(TypedDict, total=False):
    deal: dict
    entity_id: str                  # optional: officer picked the record
    candidates: list[dict]
    options: list[dict]
    screening: dict                 # ScreeningResult (facts + evidence)
    links: list[dict]
    signals: list[str]
    patterns: list[dict]
    suggested_links: list[dict]
    findings: list[dict]
    open_questions: list[str]
    summary: str
    narrative: dict
    narrative_issues: list[str]
    owner_tree: list[dict]
    generated_by: str
    critique: list[str]
    validation: dict                # finding id → problems
    retries: int
    withheld: list[dict]
    decision: dict
    final_verdict: str
    report_paths: dict
    timings: dict


def _timed(state: ScreeningState, stage: str, started: float) -> dict:
    return {**state.get("timings", {}), stage: round(time.monotonic() - started, 3)}


def _result(state: ScreeningState) -> ScreeningResult:
    return ScreeningResult.model_validate(state["screening"])


# ── Nodes ────────────────────────────────────────────────────────────────────

def match_supplier(state: ScreeningState) -> ScreeningState:
    started = time.monotonic()
    deal = Deal.model_validate(state["deal"])
    if not deal.deal_id:
        deal.deal_id = "DL-" + uuid.uuid4().hex[:8].upper()
    candidates, options = step_match(deal, state.get("entity_id"))
    return {"deal": deal.model_dump(), "candidates": [c.model_dump(by_alias=True) for c in candidates],
            "options": [o.model_dump(by_alias=True) for o in options], "timings": _timed(state, "match", started)}


def apply_rules(state: ScreeningState) -> ScreeningState:
    """Walk the ownership chain (Cypher) and apply the 50% rule (Python). Decides the verdict."""
    from app.schemas.deal import MatchCandidate

    started = time.monotonic()
    deal = Deal.model_validate(state["deal"])
    alerts = trade_alerts(deal.hs_code)
    options = [MatchCandidate.model_validate(o) for o in state["options"]]
    matched, verdict, links = step_rules(options, alerts)
    result = ScreeningResult(deal=deal, candidates=state["candidates"], matched=matched, verdict=verdict,
                             trade_alerts=alerts)
    return {"screening": result.model_dump(by_alias=True), "links": links,
            "timings": _timed(state, "rules", started)}


def gather_context(state: ScreeningState) -> ScreeningState:
    """Evidence + approved past-case lessons + unreviewed suggested links (the GraphRAG context)."""
    started = time.monotonic()
    result = step_evidence(_result(state), state.get("links", []))
    signals = drafting.signals_for(result)
    patterns = find_patterns(signals)
    if llm_available() and result.verdict:
        try:   # semantic lessons too, when embeddings exist
            seen = {p["id"] for p in patterns}
            text = " ".join(r.text for r in result.verdict.reasons)
            patterns += [p for p in similar_patterns(text, get_embeddings(), 2) if p["id"] not in seen]
        except Exception:  # noqa: BLE001 - vector index may not exist yet
            pass
    suggested = suggested_links_for(sorted(result.entities)) if result.entities else []
    result.suggested_links = suggested
    dumped = result.model_dump(by_alias=True)
    tree = drafting.owner_tree(state.get("links", []), dumped["entities"],
                               dumped["verdict"]["chain"] if dumped["verdict"] else [])
    return {"screening": dumped, "signals": signals, "patterns": patterns, "owner_tree": tree,
            "suggested_links": suggested, "timings": _timed(state, "context", started)}


def draft_findings(state: ScreeningState, llm=None) -> ScreeningState:
    started = time.monotonic()
    result = _result(state)
    llm = llm or (get_chat_model() if llm_available() else None)
    if llm is None:
        drafted, by = drafting.template_findings(result, state.get("patterns", [])), "template (no LLM)"
    else:
        feedback = [f"{fid}: {p}" for fid, probs in state.get("validation", {}).items() for p in probs]
        feedback += state.get("critique", []) + state.get("narrative_issues", [])
        payload = drafting.facts_payload(result, state.get("patterns", []), state.get("suggested_links", []),
                                         state.get("owner_tree", []))
        drafted = drafting.llm_findings(llm, payload, feedback, state.get("findings", []))
        by = f"llm:{getattr(llm, 'model_name', 'llm')}"
    return {"findings": [f.model_dump() for f in drafted.findings], "open_questions": drafted.open_questions,
            "summary": drafted.summary, "generated_by": by,
            "narrative": (drafted.narrative or drafting.template_narrative(result, state.get("patterns", []))).model_dump(),
            "retries": state.get("retries", 0) + 1,
            "timings": _timed(state, f"draft_{state.get('retries', 0) + 1}", started)}


def critic(state: ScreeningState, llm=None) -> ScreeningState:
    """Second LLM pass looking for unsupported claims (skipped for template findings)."""
    if state.get("generated_by", "").startswith("template"):
        return {"critique": []}
    started = time.monotonic()
    llm = llm or get_chat_model()
    payload = drafting.facts_payload(_result(state), state.get("patterns", []), state.get("suggested_links", []))
    review = drafting.llm_critique(llm, payload, state["findings"])
    return {"critique": review.issues + review.revision_instructions, "timings": _timed(state, "critic", started)}


def validate(state: ScreeningState) -> ScreeningState:
    result = _result(state)
    numbers = allowed_numbers(result) | {f"{round(float(v), 2):g}" for t in state.get("owner_tree", [])
                                         for v in (t["pct_low"], t["pct_high"]) if v is not None}
    tree = state.get("owner_tree", [])     # every owner the LLM was shown may be cited
    ids = allowed_ids(result, state.get("patterns", [])) | {t["owner"] for t in tree} | {t["asset"] for t in tree}
    issues = validate_findings(state["findings"], ids, numbers)
    return {"validation": issues, "narrative_issues": validate_narrative(state.get("narrative"), numbers)}


def route_after_validate(state: ScreeningState) -> str:
    max_retries = get_settings().max_agent_retries
    retries = state.get("retries", 0)
    # Code-check failures always get a retry; critic notes only trigger the first one (critics rarely run dry).
    needs_fix = bool(state.get("validation")) or bool(state.get("narrative_issues")) or \
        (bool(state.get("critique")) and retries < 2)
    return "draft_findings" if needs_fix and retries <= max_retries else "finalize"


def finalize(state: ScreeningState) -> ScreeningState:
    """Keep findings that pass the checks; withhold the rest (with their problems) for transparency."""
    issues = state.get("validation", {})
    kept = [f for f in state["findings"] if f["id"] not in issues]
    withheld = [{"finding": f, "issues": issues[f["id"]]} for f in state["findings"] if f["id"] in issues]
    out = {"findings": kept, "withheld": withheld}
    if state.get("narrative_issues"):     # narrative still wrong after retries → fixed-wording narrative
        out["narrative"] = drafting.template_narrative(_result(state), state.get("patterns", [])).model_dump()
        withheld.append({"finding": {"id": "NARRATIVE", "title": "LLM report narrative"},
                         "issues": state["narrative_issues"]})
    return out


def officer_review(state: ScreeningState) -> ScreeningState:
    """Pause for the officer. An invalid answer pauses again with the problem (LangGraph validation loop)."""
    result = _result(state)
    request = {
        "message": "Approve the verdict or override it with a reason.",
        "verdict": result.verdict.model_dump() if result.verdict else None,
        "findings": state.get("findings", []), "withheld": state.get("withheld", []),
        "open_questions": state.get("open_questions", []), "critic_notes": state.get("critique", []),
    }
    while True:
        answer = interrupt(request)
        try:
            decision = OfficerDecision.model_validate(answer or {})
        except ValueError as exc:
            request = {**request, "error": f"Invalid decision: {exc}"}
            continue
        if decision.action == "override" and (not decision.final_verdict or not decision.reason.strip()):
            request = {**request, "error": "An override needs final_verdict and a reason."}
            continue
        break
    final = decision.final_verdict if decision.action == "override" else result.verdict.verdict
    return {"decision": decision.model_dump(), "final_verdict": final}


def save_report(state: ScreeningState) -> ScreeningState:
    record = {"deal_id": state["deal"]["deal_id"], "screening": state["screening"],
              "findings": state.get("findings", []), "withheld": state.get("withheld", []),
              "open_questions": state.get("open_questions", []), "summary": state.get("summary", ""),
              "narrative": state.get("narrative", {}), "owner_tree": state.get("owner_tree", []),
              "suggested_links": state.get("suggested_links", []),
              "critic_notes": state.get("critique", []), "patterns_used": state.get("patterns", []),
              "generated_by": state.get("generated_by", ""), "decision": state["decision"],
              "final_verdict": state["final_verdict"], "timings": state.get("timings", {})}
    return {"report_paths": save_all(record)}


# ── Graph ────────────────────────────────────────────────────────────────────

def compile_screening_workflow(llm=None, checkpointer=None):
    builder = StateGraph(ScreeningState)
    builder.add_node("match_supplier", match_supplier)
    builder.add_node("apply_rules", apply_rules)
    builder.add_node("gather_context", gather_context)
    builder.add_node("draft_findings", lambda s: draft_findings(s, llm))
    builder.add_node("critic", lambda s: critic(s, llm))
    builder.add_node("validate", validate)
    builder.add_node("finalize", finalize)
    builder.add_node("officer_review", officer_review)
    builder.add_node("save_report", save_report)
    builder.add_edge(START, "match_supplier")
    builder.add_edge("match_supplier", "apply_rules")
    builder.add_edge("apply_rules", "gather_context")
    builder.add_edge("gather_context", "draft_findings")
    builder.add_edge("draft_findings", "critic")
    builder.add_edge("critic", "validate")
    builder.add_conditional_edges("validate", route_after_validate,
                                  {"draft_findings": "draft_findings", "finalize": "finalize"})
    builder.add_edge("finalize", "officer_review")
    builder.add_edge("officer_review", "save_report")
    builder.add_edge("save_report", END)
    return builder.compile(checkpointer=checkpointer or get_checkpointer())
