"""Read-only endpoints: entity search/details, bounded subgraph for the graph view, Q&A, lessons, reports."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.llm import llm_available
from app.core.neo4j import get_driver, run_read
from app.indexing import past_cases
from app.retrieval import graph_qa
from app.retrieval.entity_match import match_supplier
from app.retrieval.evidence import entity_briefs, listings_for
from app.retrieval.ownership import subgraph

router = APIRouter()


@router.get("/entities/search", tags=["entities"])
def search(q: str = Query(min_length=2), country: str = "", identifier: str = "", limit: int = Query(5, le=20)):
    return [c.model_dump(by_alias=True) for c in match_supplier(q, country, identifier, limit)]


@router.get("/entities/{entity_id}", tags=["entities"])
def entity(entity_id: str):
    briefs = entity_briefs([entity_id])
    if entity_id not in briefs:
        raise HTTPException(404, "Unknown entity")
    flags = run_read("MATCH (e:Entity {id:$id}) RETURN e.us50_status AS us50_status, e.us50_level AS us50_level, "
                     "e.us50_share_low AS us50_share_low, e.any50_status AS any50_status, "
                     "e.description AS description", id=entity_id)[0]
    return {**briefs[entity_id].model_dump(by_alias=True), **flags,
            "listings": [l.model_dump() for l in listings_for([entity_id])]}


@router.get("/graph/subgraph", tags=["graph"])
def graph(id: str, depth: int = Query(2, ge=1, le=3), limit: int = Query(300, ge=10, le=300)):
    """Nodes + edges around one entity, capped so the React graph view stays fast."""
    try:
        return subgraph(id, depth, limit)
    except KeyError:
        raise HTTPException(404, "Unknown entity") from None


class Question(BaseModel):
    question: str


@router.post("/ask", tags=["graph"])
def ask(body: Question):
    if not llm_available():
        raise HTTPException(503, "Q&A needs an AI key in backend/.env.")
    return graph_qa.ask(body.question)


@router.get("/patterns", tags=["memory"])
def patterns(status: str | None = Query(None, pattern="^(silver|gold)$")):
    return past_cases.list_patterns(status)


class Approval(BaseModel):
    ids: list[str]
    approver: str


@router.post("/patterns/approve", tags=["memory"])
def approve(body: Approval):
    return {"approved": past_cases.approve(get_driver(), body.ids, body.approver)}


@router.get("/reports", tags=["reports"])
def reports(limit: int = Query(50, le=500)):
    path = get_settings().storage_dir / "decisions.db"
    if not path.exists():
        return []
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT deal_id, supplier, matched_id, verdict, risk_score, action, final_verdict, "
                          "reason, officer, decided_at, generated_by FROM decisions ORDER BY decided_at DESC "
                          "LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


@router.post("/reports/{deal_id}/rebuild", tags=["reports"])
def rebuild_report(deal_id: str):
    """Re-render the Markdown and PDF from the saved JSON record."""
    from app.exports.report import rebuild
    try:
        return rebuild(deal_id)
    except FileNotFoundError:
        raise HTTPException(404, "No saved report for this deal") from None


@router.get("/stats", tags=["reports"])
def stats():
    """Headline numbers for a dashboard."""
    graph = run_read("""MATCH (e:Entity) WITH count(e) AS entities, sum(CASE WHEN e.is_sanctioned THEN 1 ELSE 0 END)
                        AS sanctioned, sum(CASE WHEN e.us50_status = 'BLOCKED' AND NOT e.is_sanctioned THEN 1 ELSE 0
                        END) AS hidden RETURN entities, sanctioned, hidden""")[0]
    links = run_read("MATCH ()-[r:OWNS {status:'live'}]->() RETURN count(r) AS n")[0]["n"]
    suggested = run_read("MATCH ()-[r:SUGGESTED_LINK]->() RETURN count(r) AS n")[0]["n"]
    return {**graph, "live_ownership_links": links, "suggested_links": suggested,
            "gold_lessons": len(past_cases.list_patterns("gold")), "decisions": len(reports(500)),
            "data_snapshot": get_settings().data_snapshot_date}


@router.get("/reports/{deal_id}.{fmt}", tags=["reports"])
def report_file(deal_id: str, fmt: str):
    if fmt not in ("json", "md", "pdf") or not deal_id.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(400, "Bad report name")
    path = get_settings().storage_dir / "reports" / f"{deal_id}.{fmt}"
    if not path.exists():
        raise HTTPException(404, "No report for this deal yet")
    return FileResponse(path, filename=path.name)
