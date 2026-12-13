"""The web app's API (the browser calls /api/* → /web/*). A small, user-facing surface: chats, reports, the 3D
graph and health. Responses carry no internal details (no model, tools, record sources or stack traces)."""
from __future__ import annotations

import json
import re
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.chat import service, store
from app.core.auth import current_user, require_admin
from app.core.config import get_settings
from app.core.llm import get_embeddings, llm_available
from app.core.neo4j import run_read
from app.core.security import rate_limit, safe_id
from app.guardrails import MAX_INPUT_CHARS
from app.retrieval import graph3d
from app.schemas.findings import OfficerDecision
from app.workflows import screening_service

router = APIRouter(prefix="/web", tags=["web app"], dependencies=[Depends(current_user)])   # signed in only
User = dict
VERDICTS = ("BLOCKED", "REVIEW", "CLEAR")


# ── health ──────────────────────────────────────────────────────────────────
@router.get("/health")
def health() -> dict:
    try:
        records = run_read("MATCH (e:Entity) RETURN count(e) AS n")[0]["n"]
    except Exception:  # noqa: BLE001
        records = 0
    assistant = llm_available()
    return {"status": "ok" if records and assistant else "degraded", "records": records, "assistant": assistant}


# ── chats ───────────────────────────────────────────────────────────────────
class Message(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_INPUT_CHARS * 2)   # trimmed + checked again by guardrails


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=80)


def _chat_summary(c: dict) -> dict:
    return {**{k: c[k] for k in ("id", "title", "created_at", "updated_at")}, "owner": c.get("owner") or ""}


def _admin(user: User) -> bool:
    return user["role"] == "admin"


def _chat(chat_id: str, user: User) -> dict:
    chat = store.get_chat(safe_id(chat_id, "chat"))
    if chat is None or not store.can_see(chat, user["email"], _admin(user)):
        raise HTTPException(404, "This conversation no longer exists.")
    return chat


@router.get("/chats", dependencies=[Depends(rate_limit("read"))])
def list_chats(limit: int = Query(200, ge=1, le=500), user: User = Depends(current_user)) -> list[dict]:
    return [_chat_summary(c) for c in store.list_chats(limit, owner=user["email"], is_admin=_admin(user))]


@router.post("/chats", dependencies=[Depends(rate_limit("read"))])
def create_chat(user: User = Depends(current_user)) -> dict:
    return _chat_summary(store.create_chat(owner=user["email"]))


def plain_snippet(text: str, limit: int = 140) -> str:
    """Markdown → one plain line for search previews."""
    text = re.sub(r"\|?\s*:?-{3,}:?\s*", " ", text)              # table rules
    text = re.sub(r"[*_`]+", "", text)                                # emphasis, code
    text = re.sub(r"[#>|]+", " ", text)                               # headings, quotes, table cells
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)            # links → text
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


@router.get("/chats/search", dependencies=[Depends(rate_limit("read"))])
def search_chats(q: str = Query(min_length=2, max_length=200), user: User = Depends(current_user)) -> list[dict]:
    if not llm_available():
        return []
    hits = store.search(get_embeddings().embed_query(q), limit=8, owner=user["email"], is_admin=_admin(user))
    best: dict[str, dict] = {}
    for h in hits:          # one hit per chat, best first
        if h["chat_id"] not in best:
            best[h["chat_id"]] = {"chat_id": h["chat_id"], "chat_title": h["chat_title"],
                                  "snippet": plain_snippet(h["content"]), "score": h["score"]}
    return list(best.values())


@router.get("/chats/{chat_id}", dependencies=[Depends(rate_limit("read"))])
def get_chat(chat_id: str, user: User = Depends(current_user)) -> dict:
    chat = _chat(chat_id, user)
    messages = [{"id": m["id"], "role": m["role"], "content": m["content"], "created_at": m["created_at"],
                 "reports": m.get("attachments", [])} for m in store.messages(chat["id"])]
    return {**_chat_summary(chat), "messages": messages}


@router.patch("/chats/{chat_id}", dependencies=[Depends(rate_limit("read"))])
def rename_chat(chat_id: str, body: Rename, user: User = Depends(current_user)) -> dict:
    chat = _chat(chat_id, user)
    store.rename_chat(chat["id"], " ".join(body.title.split()))
    return _chat_summary(store.get_chat(chat["id"]))


@router.delete("/chats/{chat_id}", dependencies=[Depends(rate_limit("read"))])
def delete_chat(chat_id: str, user: User = Depends(current_user)) -> dict:
    return {"deleted": store.delete_chat(_chat(chat_id, user)["id"])}


def _sse(events: Iterator[dict]) -> Iterator[str]:
    for event in events:
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post("/chats/{chat_id}/stream", dependencies=[Depends(rate_limit("chat"))])
def stream_message(chat_id: str, body: Message, user: User = Depends(current_user)) -> StreamingResponse:
    chat = _chat(chat_id, user)
    if not llm_available():
        raise HTTPException(503, "The assistant is unavailable right now.")
    return StreamingResponse(_sse(service.stream(chat["id"], body.content, actor=user)), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── reports ─────────────────────────────────────────────────────────────────
class Decision(BaseModel):
    action: str = Field(pattern="^(approve|override)$")
    final_verdict: str | None = Field(None, pattern="^(BLOCKED|REVIEW|CLEAR)$")
    reason: str = Field("", max_length=1000)


def _known_ids(view: dict) -> set[str]:
    ids = set((view.get("entities") or {}).keys())
    ids |= {c.get("id") for c in view.get("candidates") or [] if c.get("id")}
    ids |= {t.get(k) for t in view.get("owner_tree") or [] for k in ("owner", "asset") if t.get(k)}
    if (view.get("matched") or {}).get("id"):
        ids.add(view["matched"]["id"])
    return ids


def hide_ids(text: str, ids: set[str]) -> str:
    """Record IDs are for the system, not for readers: drop them (and a leading 'record') from user-facing text."""
    for i in sorted(ids, key=len, reverse=True):
        e = re.escape(i)
        text = re.sub(rf"\s*\((?:record\s+|ID\s+)?{e}\)", "", text)        # "(NK-…)" → ""
        text = re.sub(rf"\b(?:the\s+)?record\s+(?:ID\s+)?{e}", "a listed record", text)
        text = re.sub(rf"\s*\b{e}\b", "", text)
    return re.sub(r"\s+([,.;:])", r"\1", re.sub(r"[ \t]{2,}", " ", text)).strip()


def report_card(view: dict) -> dict:
    verdict = view.get("verdict") or {}
    ids = _known_ids(view)
    matched = view.get("matched") or {}
    narrative = view.get("narrative") or {}
    done = view["status"] == "done"
    return {
        "deal_id": view["thread_id"],
        "status": "done" if done else "awaiting_officer",
        "supplier": matched.get("name") or (view.get("deal") or {}).get("supplier_name", ""),
        "verdict": verdict.get("verdict", "REVIEW"),
        "risk_score": verdict.get("risk_score", 0),
        "final_verdict": view.get("final_verdict"),
        "summary": hide_ids(narrative.get("executive_summary") or view.get("summary", ""), ids),
        "reasons": [hide_ids(r["text"], ids) for r in verdict.get("reasons", [])][:3],
        "node_id": matched.get("id"),
        "pdf_url": f"/api/reports/{view['thread_id']}/pdf" if done else None,
    }


def _screening(deal_id: str) -> dict:
    try:
        return screening_service.get(safe_id(deal_id, "report"))
    except screening_service.ScreeningError:
        raise HTTPException(404, "Report not found.") from None


@router.get("/reports/{deal_id}", dependencies=[Depends(rate_limit("read"))])
def get_report(deal_id: str) -> dict:
    return report_card(_screening(deal_id))


@router.post("/reports/{deal_id}/decision", dependencies=[Depends(rate_limit("report"))])
def decide(deal_id: str, body: Decision, user: User = Depends(require_admin)) -> dict:
    _screening(deal_id)
    if body.action == "override" and (not body.final_verdict or not body.reason.strip()):
        raise HTTPException(422, "Choose a verdict and give a reason.")
    try:
        view = screening_service.decide(deal_id, OfficerDecision(
            action=body.action, final_verdict=body.final_verdict if body.action == "override" else None,
            reason=body.reason.strip(), officer=user["email"]))
    except (ValueError, screening_service.ScreeningError) as exc:
        status = getattr(exc, "status", 422)
        raise HTTPException(status, "This report already has a decision." if status == 409
                            else "That decision could not be recorded.") from None
    return report_card(view)


@router.get("/reports/{deal_id}/pdf", dependencies=[Depends(rate_limit("read"))])
def report_pdf(deal_id: str) -> FileResponse:
    safe_id(deal_id, "report")
    folder = (get_settings().storage_dir / "reports").resolve()
    path = (folder / f"{deal_id}.pdf").resolve()
    if path.parent != folder or not path.exists():
        raise HTTPException(404, "The PDF is ready once the report is approved.")
    return FileResponse(path, media_type="application/pdf", filename=f"TradeGuard-report-{deal_id}.pdf")


# ── knowledge graph (headings only) ─────────────────────────────────────────
@router.get("/graph/overview", dependencies=[Depends(rate_limit("graph"))])
def graph_overview() -> dict:
    return graph3d.overview()


@router.get("/graph/focus", dependencies=[Depends(rate_limit("graph"))])
def graph_focus(node: str = Query(min_length=1, max_length=100)) -> dict:
    try:
        return graph3d.focus(safe_id(node, "record"))
    except KeyError:
        raise HTTPException(404, "Record not found.") from None


@router.get("/graph/search", dependencies=[Depends(rate_limit("graph"))])
def graph_search(q: str = Query(min_length=2, max_length=120)) -> list[dict]:
    return graph3d.search(q)
