"""Tools the chat assistant can call. Each returns compact JSON built from the graph and the rules engine,
so numbers in answers come from code, not from the model."""
from __future__ import annotations

import json

from langchain_core.tools import tool

from app.core.config import get_settings
from app.core.llm import get_embeddings, llm_available
from app.core.neo4j import run_read
from app.retrieval.entity_match import match_supplier
from app.retrieval.evidence import entity_briefs, listings_for
from app.retrieval.ownership import fetch_up_chain
from app.retrieval.screen import screen
from app.schemas.deal import Deal

MAX_CHARS = 6000


def _out(data) -> str:
    text = json.dumps(data, ensure_ascii=False, default=str)
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + " …(truncated)"


@tool
def screen_supplier(supplier_name: str, country: str = "", hs_code: str = "") -> str:
    """Screen a supplier name with the rules engine (US OFAC 50% rule, 3 ownership levels).
    Returns the verdict (BLOCKED / REVIEW / CLEAR), risk score, reasons, matched record and counted chain."""
    result = screen(Deal(supplier_name=supplier_name, supplier_country=country, hs_code=hs_code))
    v = result.verdict
    names = {i: e.name for i, e in result.entities.items()}
    return _out({
        "matched": result.matched.model_dump(by_alias=True) if result.matched else None,
        "other_candidates": [{"id": c.id, "name": c.name, "confidence": c.confidence} for c in result.candidates[1:4]],
        "verdict": v.verdict, "risk_score": v.risk_score, "reasons": [r.text for r in v.reasons],
        "blocked_share_low_pct": v.blocked_share_low, "blocked_share_high_pct": v.blocked_share_high,
        "counted_chain": [{"owner": names.get(c.owner_id, c.owner_id), "owner_status": c.owner_status,
                           "owns": names.get(c.asset_id, c.asset_id), "pct": c.pct_low} for c in v.chain[:15]],
        "data_snapshot": v.data_snapshot})


@tool
def search_entities(name: str, country: str = "") -> str:
    """Find records in the sanctions/ownership graph by name (fuzzy). Returns IDs and match confidence."""
    return _out([c.model_dump(by_alias=True) for c in match_supplier(name, country, limit=8)])


@tool
def entity_details(entity_id: str) -> str:
    """Details of one record: type, countries, sanctions status, 50%-rule flags, listings, direct owners and
    direct holdings (live links only)."""
    briefs = entity_briefs([entity_id])
    if entity_id not in briefs:
        return _out({"error": f"No record with id {entity_id}"})
    flags = run_read("""MATCH (e:Entity {id:$id})
        OPTIONAL MATCH (o:Entity)-[r:OWNS {status:'live'}]->(e)
        WITH e, collect({id:o.id, name:o.name, pct_low:r.pct_low, pct_high:r.pct_high,
                         sanctioned:o.is_sanctioned})[..15] AS owners
        OPTIONAL MATCH (e)-[r2:OWNS {status:'live'}]->(a:Entity)
        RETURN e.us50_status AS us50_status, e.us50_level AS us50_level, e.us50_share_low AS us50_share_low,
               e.description AS description, [x IN owners WHERE x.id IS NOT NULL] AS owners,
               [x IN collect({id:a.id, name:a.name, pct_low:r2.pct_low})[..15] WHERE x.id IS NOT NULL] AS holdings""",
                     id=entity_id)[0]
    return _out({**briefs[entity_id].model_dump(by_alias=True), **flags,
                 "listings": [{"authority": l.authority, "program": l.program, "date": l.listing_date,
                               "kind": l.kind} for l in listings_for([entity_id])[:8]]})


@tool
def ownership_chain(entity_id: str) -> str:
    """All live owners above a record, up to 3 levels, with shares (pct_low/pct_high; null = unknown)."""
    try:
        chain = fetch_up_chain(entity_id, get_settings().ownership_max_depth)
    except KeyError:
        return _out({"error": f"No record with id {entity_id}"})
    names = {l["owner"]: l["owner_name"] for l in chain["links"]} | {chain["supplier"]["id"]: chain["supplier"]["name"]}
    return _out({"record": chain["supplier"]["name"], "links": [
        {"owner": l["owner_name"], "owner_id": l["owner"], "owner_sanctioned": l["owner_sanctioned"],
         "owns": names.get(l["asset"], l["asset"]), "pct_low": l["low"], "pct_high": l["high"]}
        for l in chain["links"][:40]]})


@tool
def ask_graph(question: str) -> str:
    """Answer a free-form question about the graph (counts, lists, who-owns-what) with a read-only Cypher query.
    Use when the other tools don't fit."""
    from app.retrieval.graph_qa import ask
    result = ask(question)
    return _out({k: result[k] for k in ("cypher", "rows", "answer", "error")})


@tool
def past_case_lessons(topic: str) -> str:
    """Officer-approved lessons from past (synthetic) compliance cases related to a topic."""
    from app.indexing.past_cases import list_patterns, similar_patterns
    try:
        found = similar_patterns(topic, get_embeddings(), 3) if llm_available() else []
    except Exception:  # noqa: BLE001 - no vector index yet
        found = []
    return _out(found or list_patterns("gold")[:5])


def chat_account(chat_id: str, actor: dict | None = None) -> tuple[str, bool]:
    """(email, is admin) of the account typing in the chat: the signed-in actor when known, else the chat's owner."""
    from app.chat import store
    from app.core import auth
    if actor:
        return actor["email"], actor.get("role") == "admin"
    owner = (store.get_chat(chat_id) or {}).get("owner", "")
    account = auth.get_user(owner) if owner else None
    return owner, bool(account and account["role"] == "admin")


def make_recall_tool(chat_id: str, actor: dict | None = None):
    @tool
    def recall_past_chats(query: str) -> str:
        """Search the user's earlier saved conversations (other chats) for messages related to the query."""
        from app.chat import store
        # Only chats the chat's owner started, even for admins: other accounts' text must not enter this chat
        # (it would leak into a chat they can't see, or could steer the decision tool in an admin's chat).
        owner = (store.get_chat(chat_id) or {}).get("owner", "")
        return _out(store.search(get_embeddings().embed_query(query), exclude_chat=chat_id,
                                 owner=owner, is_admin=False))
    return recall_past_chats


REPORT_TOOLS = ("create_screening_report", "submit_officer_decision", "report_status")


def _report_summary(view: dict) -> dict:
    v = view.get("verdict") or {}
    return {
        "deal_id": view["thread_id"], "status": view["status"],
        "matched": (view.get("matched") or {}).get("name"), "verdict": v.get("verdict"),
        "risk_score": v.get("risk_score"), "reasons": [r["text"] for r in v.get("reasons", [])],
        "findings": [f"{f['materiality']}: {f['title']}" for f in view.get("findings", [])],
        "open_questions": view.get("open_questions", []),
        "executive_summary": (view.get("narrative") or {}).get("executive_summary", ""),
        "final_verdict": view.get("final_verdict"), "decision": view.get("decision"),
        "next_step": ("The report is drafted and waits for the officer. Ask the user to approve, or to override "
                      "with a final verdict and a reason." if view["status"] == "awaiting_officer" else
                      "The PDF report is ready. Download buttons appear under your message automatically; "
                      "do not write links or file paths."),
    }


def make_report_tools(chat_id: str, actor: dict | None = None) -> list:
    from app.chat import store
    from app.schemas.findings import OfficerDecision
    from app.workflows import screening_service

    @tool
    def create_screening_report(supplier_name: str, supplier_country: str = "", hs_code: str = "",
                                product: str = "", buyer: str = "", amount: float = 0.0,
                                entity_id: str = "") -> str:
        """Create a full screening report for a supplier: runs the screening agent (rules, ownership chain,
        LLM findings, critic, code checks) and drafts the PDF report. The report is finalised only after the
        officer's decision (use submit_officer_decision when the user gives it). Takes 30-60 seconds.
        Pass entity_id if the user picked a specific record."""
        from app.schemas.deal import Deal
        deal = Deal(supplier_name=supplier_name, supplier_country=supplier_country, hs_code=hs_code,
                    product=product, buyer=buyer, amount=amount or None, payment_type="")
        try:
            view = screening_service.start(deal, entity_id or None)
        except screening_service.ScreeningError as exc:
            return _out({"error": str(exc)})
        chat = store.get_chat(chat_id)
        if chat and not chat["deal_id"]:
            store.set_deal(chat_id, view["thread_id"])     # this deal becomes the chat's focus
        return _out(_report_summary(view))

    @tool
    def submit_officer_decision(deal_id: str, action: str, final_verdict: str = "", reason: str = "") -> str:
        """Record the officer's decision on a drafted report and generate the final PDF.
        ONLY call this when the user's latest message explicitly says to approve, or to override with a final
        verdict (BLOCKED / REVIEW / CLEAR) and a reason. Never choose the decision yourself.
        action: 'approve' or 'override'. Only admin accounts may decide."""
        owner, is_admin = chat_account(chat_id, actor)
        if not is_admin:
            return _out({"error": "Only an admin account can approve a report or change its verdict. "
                                  "The report is waiting for an admin."})
        chat_owner = (store.get_chat(chat_id) or {}).get("owner", "")
        if chat_owner and chat_owner != owner:
            # Another account wrote this conversation; its text could steer the model. Decide by explicit click.
            return _out({"error": "This chat belongs to another account. Use the Approve or Change verdict "
                                  "button on the report card to record the decision."})
        try:
            decision = OfficerDecision(action=action.strip().lower(), reason=reason,
                                       final_verdict=final_verdict.strip().upper() or None,
                                       officer=owner + " (via assistant)")
            view = screening_service.decide(deal_id, decision)
        except (ValueError, screening_service.ScreeningError) as exc:
            return _out({"error": str(exc)})
        return _out(_report_summary(view))

    @tool
    def report_status(deal_id: str) -> str:
        """Status of a screening report: awaiting the officer, or done with downloadable files."""
        try:
            return _out(_report_summary(screening_service.get(deal_id)))
        except screening_service.ScreeningError as exc:
            return _out({"error": str(exc)})

    return [create_screening_report, submit_officer_decision, report_status]


def all_tools(chat_id: str, actor: dict | None = None) -> list:
    return [screen_supplier, search_entities, entity_details, ownership_chain, ask_graph, past_case_lessons,
            make_recall_tool(chat_id, actor), *make_report_tools(chat_id, actor)]


def screening_context(deal_id: str) -> str:
    """Compact facts of a screened deal (from its saved report, else the paused screening) for the chat memory."""
    from app.core.security import SAFE_ID
    if not deal_id or not SAFE_ID.match(deal_id):
        return ""
    path = get_settings().storage_dir / "reports" / f"{deal_id}.json"
    if path.exists():
        record = json.loads(path.read_text(encoding="utf-8"))
    else:
        from app.workflows.screening_graph import compile_screening_workflow
        record = compile_screening_workflow().get_state({"configurable": {"thread_id": deal_id}}).values
        if not record:
            return ""
    s = record["screening"]
    v, names = s["verdict"], {i: e["name"] for i, e in s.get("entities", {}).items()}
    facts = {
        "deal_id": deal_id, "supplier_typed": s["deal"]["supplier_name"],
        "matched": (s.get("matched") or {}).get("name"), "matched_id": (s.get("matched") or {}).get("id"),
        "verdict": v["verdict"], "risk_score": v["risk_score"], "reasons": [r["text"] for r in v["reasons"]],
        "counted_chain": [f"{names.get(c['owner_id'], c['owner_id'])} ({c['owner_status']}) owns "
                          f"{'unknown' if c['pct_low'] is None else str(c['pct_low']) + '%'} of "
                          f"{names.get(c['asset_id'], c['asset_id'])}" for c in v["chain"][:12]],
        "findings": [f"{f['title']}: {f['explanation']}" for f in record.get("findings", [])][:6],
        "officer_decision": record.get("decision"), "final_verdict": record.get("final_verdict"),
        "data_snapshot": v["data_snapshot"]}
    return json.dumps(facts, ensure_ascii=False)
