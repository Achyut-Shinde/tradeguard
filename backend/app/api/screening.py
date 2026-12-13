"""Deal screening endpoints: start a screening (agent pauses for the officer), decide, batch."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.retrieval.screen import screen
from app.schemas.deal import Deal
from app.schemas.findings import OfficerDecision
from app.workflows import screening_service as service

router = APIRouter(prefix="/screen", tags=["screening"])
BATCH_MAX = 500


class ScreenRequest(BaseModel):
    deal: Deal
    entity_id: str | None = Field(None, description="Officer-picked record; skips name matching")


def _call(fn, *args):
    try:
        return fn(*args)
    except service.ScreeningError as exc:
        raise HTTPException(exc.status, str(exc)) from None


@router.post("")
def start_screening(body: ScreenRequest) -> dict:
    """Run the agent for one deal up to the officer review pause."""
    return _call(service.start, body.deal, body.entity_id)


@router.get("/{thread_id}")
def get_screening(thread_id: str) -> dict:
    return _call(service.get, thread_id)


@router.post("/{thread_id}/decision")
def decide(thread_id: str, decision: OfficerDecision) -> dict:
    """Officer approves or overrides; the agent then saves the report."""
    return _call(service.decide, thread_id, decision)


class BatchRequest(BaseModel):
    deals: list[Deal]


@router.post("/batch")
def batch(body: BatchRequest) -> dict:
    """Rules-only screening of many deals (no LLM, no pause): a fast first pass over a payment file."""
    if len(body.deals) > BATCH_MAX:
        raise HTTPException(413, f"At most {BATCH_MAX} deals per batch.")
    rows = []
    for deal in body.deals:
        result = screen(deal)
        v = result.verdict
        rows.append({"deal_id": deal.deal_id, "supplier_name": deal.supplier_name,
                     "matched_id": result.matched.id if result.matched else None,
                     "matched_name": result.matched.name if result.matched else None,
                     "confidence": result.matched.confidence if result.matched else None,
                     "verdict": v.verdict, "risk_score": v.risk_score, "reasons": [r.code for r in v.reasons],
                     "seconds": result.seconds})
    counts = {k: sum(1 for r in rows if r["verdict"] == k) for k in ("BLOCKED", "REVIEW", "CLEAR")}
    return {"counts": counts, "results": rows}
