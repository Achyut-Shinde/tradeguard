"""Start, read and decide a screening (the agent run + its officer pause). Shared by the API and the chat
assistant, so both follow exactly the same flow: rules → findings → checks → officer → report."""
from __future__ import annotations

import uuid

from langgraph.types import Command

from app.schemas.deal import Deal
from app.schemas.findings import OfficerDecision
from app.workflows.screening_graph import compile_screening_workflow


class ScreeningError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def _paused(flow, thread_id: str) -> dict | None:
    for task in flow.get_state(_config(thread_id)).tasks:
        if task.interrupts:
            return task.interrupts[0].value
    return None


def view(thread_id: str, values: dict, paused: dict | None) -> dict:
    """What a UI needs: the facts, the drafted findings, and whether the officer must act."""
    screening = values.get("screening", {})
    return {
        "thread_id": thread_id,
        "status": "awaiting_officer" if paused else ("done" if values.get("final_verdict") else "running"),
        "deal": values.get("deal"),
        "candidates": values.get("candidates", []),
        "matched": screening.get("matched"),
        "verdict": screening.get("verdict"),
        "entities": screening.get("entities", {}),
        "listings": screening.get("listings", []),
        "ownership_records": screening.get("link_evidence", []),
        "suggested_links": values.get("suggested_links", []),
        "patterns_used": values.get("patterns", []),
        "findings": values.get("findings", []),
        "withheld": values.get("withheld", []),
        "open_questions": values.get("open_questions", []),
        "summary": values.get("summary", ""),
        "narrative": values.get("narrative", {}),
        "owner_tree": values.get("owner_tree", []),
        "critic_notes": values.get("critique", []),
        "generated_by": values.get("generated_by", ""),
        "officer_request": paused,
        "decision": values.get("decision"),
        "final_verdict": values.get("final_verdict"),
        "report_paths": values.get("report_paths"),
        "timings": values.get("timings", {}),
    }


def start(deal: Deal, entity_id: str | None = None) -> dict:
    """Run the agent for one deal up to the officer review pause."""
    deal.deal_id = deal.deal_id or "DL-" + uuid.uuid4().hex[:8].upper()
    flow = compile_screening_workflow()
    if flow.get_state(_config(deal.deal_id)).values:
        raise ScreeningError(409, f"Deal {deal.deal_id} was already screened; open it instead.")
    inputs = {"deal": deal.model_dump()}
    if entity_id:
        inputs["entity_id"] = entity_id
    flow.invoke(inputs, _config(deal.deal_id))
    return get(deal.deal_id)


def get(thread_id: str) -> dict:
    flow = compile_screening_workflow()
    values = flow.get_state(_config(thread_id)).values
    if not values:
        raise ScreeningError(404, f"Unknown screening {thread_id}")
    return view(thread_id, values, _paused(flow, thread_id))


def decide(thread_id: str, decision: OfficerDecision) -> dict:
    """Officer approves or overrides; the agent then saves the JSON / Markdown / PDF report."""
    flow = compile_screening_workflow()
    if not flow.get_state(_config(thread_id)).values:
        raise ScreeningError(404, f"Unknown screening {thread_id}")
    if _paused(flow, thread_id) is None:
        raise ScreeningError(409, "This screening is not waiting for a decision.")
    flow.invoke(Command(resume=decision.model_dump()), _config(thread_id))
    paused = _paused(flow, thread_id)
    if paused and paused.get("error"):
        raise ScreeningError(422, paused["error"])
    return get(thread_id)
