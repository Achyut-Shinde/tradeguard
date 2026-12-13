"""Chat storage + memory trimming, narrative checks, and PDF rendering (no OpenAI, no Neo4j)."""
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.checks.validators import validate_narrative
from app.workflows.chat_graph import split_for_memory


def test_chat_store_saves_lists_searches_and_deletes(monkeypatch, tmp_path):
    from app.chat import store
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "storage_dir", tmp_path)
    a, b = store.create_chat("Kestrel review", "DL-1"), store.create_chat()
    store.add_message(a["id"], "user", "Who owns Kestrel?", embedding=[1.0, 0.0, 0.0])
    store.add_message(a["id"], "assistant", "Owner A holds 30%.", tools=["ownership_chain"], embedding=[0.9, 0.1, 0])
    store.add_message(b["id"], "user", "Unrelated", embedding=[0.0, 1.0, 0.0])
    assert [c["id"] for c in store.list_chats()][0] in {a["id"], b["id"]}
    assert store.messages(a["id"])[1]["tools"] == ["ownership_chain"]
    hits = store.search([1.0, 0.0, 0.0], exclude_chat=b["id"])
    assert hits and all(h["chat_id"] == a["id"] for h in hits)
    assert store.delete_chat(a["id"]) and store.messages(a["id"]) == []


def test_memory_keeps_tool_calls_with_their_results():
    msgs = []
    for i in range(10):
        msgs += [HumanMessage(f"q{i}"),
                 AIMessage("", tool_calls=[{"name": "t", "args": {}, "id": f"c{i}"}]),
                 ToolMessage("r", tool_call_id=f"c{i}", name="t"),
                 AIMessage(f"a{i}")]
    cut = split_for_memory(msgs, max_messages=24, keep=6)
    assert cut > 0 and isinstance(msgs[cut], HumanMessage)      # tail starts at a user turn
    assert split_for_memory(msgs[:8], max_messages=24) == 0       # short chats are not trimmed


def test_narrative_rejects_invented_percentages():
    narrative = {"executive_summary": "Blocked owners hold 55%.", "ownership_explanation": "A holds 33%.",
                 "risk_drivers": [], "mitigating_points": [], "recommended_actions": [], "data_limitations": []}
    issues = validate_narrative(narrative, {"55", "50"})
    assert issues == ["narrative states 33% which is not in the facts"]


def test_pdf_renders_with_charts_and_cyrillic_names(monkeypatch, tmp_path):
    from app.core.config import get_settings
    from app.exports.report import write_pdf

    monkeypatch.setattr(get_settings(), "storage_dir", tmp_path)
    tree = [{"owner": "B", "owner_name": "ООО Банк", "asset": "S", "asset_name": "Kestrel", "pct_low": 55.0,
             "pct_high": 55.0, "status": "LISTED", "ofac_sdn": True},
            {"owner": "C", "owner_name": "Owner C", "asset": "S", "asset_name": "Kestrel", "pct_low": None,
             "pct_high": None, "status": "OTHER", "ofac_sdn": False}]
    record = {
        "deal_id": "T-1", "generated_by": "template (no LLM)", "findings": [], "withheld": [],
        "open_questions": ["Q?"], "summary": "s", "owner_tree": tree, "patterns_used": [], "suggested_links": [],
        "critic_notes": [], "final_verdict": "BLOCKED", "decided_at": "now", "timings": {},
        "decision": {"action": "approve", "officer": "t", "reason": ""},
        "narrative": {"executive_summary": "x", "ownership_explanation": "y", "risk_drivers": ["r"],
                      "mitigating_points": [], "recommended_actions": ["a"], "data_limitations": []},
        "screening": {"deal": {"supplier_name": "Kestrel", "amount": 1000, "currency": "USD"},
                      "matched": {"id": "S", "name": "Kestrel", "confidence": 1.0, "countries": ["ae"]},
                      "entities": {"B": {"name": "ООО Банк"}}, "listings": [],
                      "verdict": {"verdict": "BLOCKED", "risk_score": 96, "reasons": [{"code": "ofac_50_rule",
                                  "text": "OFAC-blocked owners hold 55%."}], "blocked_share_low": 55.0,
                                  "blocked_share_high": 100.0, "unknown_share_links": 1, "ended_links_ignored": 0,
                                  "data_snapshot": "2026-12-11",
                                  "chain": [{"owner_id": "B", "asset_id": "S", "pct_low": 55.0, "pct_high": 55.0,
                                             "owner_status": "LISTED"}]}},
    }
    path = write_pdf(record)
    assert path.exists() and path.stat().st_size > 5000
    from pypdf import PdfReader
    pages = PdfReader(str(path)).pages
    assert len(pages) >= 3                                  # cover, body, method + audit
    text = " ".join(pg.extract_text() for pg in pages)
    assert "Key risk indicators" in text and "Page 1 of" in text
    for missing in ("Supplier identity", "How the verdict was reached", "Conclusion"):
        assert missing in text                              # filled with fixed wording when not drafted
    assert "demo" not in text.lower()


def _kpi_record(**verdict):
    base = {"verdict": "REVIEW", "risk_score": 70, "reasons": [{"code": "share_unknown", "text": "t"}],
            "blocked_share_low": 30.0, "blocked_share_high": 80.0, "unknown_share_links": 2, "ended_links_ignored": 3,
            "data_snapshot": "2026-12-11", "chain": []}
    tree = [{"owner": "A", "owner_name": "A", "asset": "S", "pct_low": 30.0, "pct_high": 30.0, "status": "LISTED",
             "ofac_sdn": True},
            {"owner": "B", "owner_name": "B", "asset": "S", "pct_low": None, "pct_high": None, "status": "OTHER",
             "ofac_sdn": False},
            {"owner": "C", "owner_name": "C", "asset": "A", "pct_low": 60.0, "pct_high": 60.0, "status": "OTHER",
             "ofac_sdn": False}]
    listings = [{"entity_id": "A", "authority": "OFAC", "program": "P1", "regime": "US", "listing_id": "l1"},
                {"entity_id": "A", "authority": "OFAC", "program": "P1", "regime": "US", "listing_id": "l2"},
                {"entity_id": "A", "authority": "HM Treasury", "program": "P2", "regime": "UK", "listing_id": "l3"}]
    return {"screening": {"matched": {"id": "S", "name": "S", "confidence": 0.8}, "candidates": [{}, {}],
                          "listings": listings, "verdict": base | verdict},
            "owner_tree": tree, "findings": [{"type": "risk_flag", "materiality": "High"}],
            "withheld": [{}], "timings": {"a": 1.0, "b": 0.5}}


def test_report_kpis_are_counted_from_the_records():
    from app.exports import kpis

    k = kpis.compute(_kpi_record())
    assert (k["owners"], k["direct_owners"], k["depth"], k["listed_owners"], k["sdn_owners"]) == (3, 2, 2, 1, 1)
    assert k["per_level"] == {1: 2, 2: 1} and k["sanctioned_per_level"] == {1: 1}
    assert k["direct_disclosed"] == 30.0                    # unknown share is not counted as disclosed
    assert k["listings"] == 2 and k["regimes"] == {"US": 1, "UK": 1}   # duplicate listing rows merged
    assert (k["findings"], k["withheld"], k["seconds"]) == (1, 1, 1.5)
    rows = {r[0]: r for r in kpis.scorecard(k)}
    assert rows["Name-match confidence"][3] == "amber"      # 80% is a weak match
    assert rows["Blocked ownership share (possible)"][3] == "amber"
    assert rows["Links with unknown share"][3] == "amber"


def test_listed_supplier_marks_the_50_percent_sum_as_not_needed():
    from app.exports import kpis

    record = _kpi_record(verdict="BLOCKED", risk_score=100, blocked_share_low=0.0, blocked_share_high=0.0,
                         reasons=[{"code": "direct_listing", "text": "listed"}])
    rows = {r[0]: r for r in kpis.scorecard(kpis.compute(record))}
    assert rows["Blocked ownership share"][1] == "not needed"
    assert "Blocked ownership share (confirmed)" not in rows


def test_report_attachments_pick_up_report_tools_only():
    import json
    from app.chat.service import report_attachments

    msgs = [ToolMessage(json.dumps({"deal_id": "DL-1", "status": "awaiting_officer", "verdict": "BLOCKED"}),
                        tool_call_id="a", name="create_screening_report"),
            ToolMessage(json.dumps({"deal_id": "DL-1", "status": "done", "final_verdict": "REVIEW"}),
                        tool_call_id="b", name="submit_officer_decision"),
            ToolMessage(json.dumps({"deal_id": "X"}), tool_call_id="c", name="screen_supplier"),
            ToolMessage("not json", tool_call_id="d", name="report_status")]
    assert report_attachments(msgs) == [{"deal_id": "DL-1", "status": "done", "verdict": "REVIEW"}]


def test_decision_tool_reports_errors_instead_of_raising(monkeypatch):
    import json
    from app.chat import tools
    from app.workflows import screening_service

    def boom(*_):
        raise screening_service.ScreeningError(409, "This screening is not waiting for a decision.")

    monkeypatch.setattr(screening_service, "decide", boom)
    monkeypatch.setattr(tools, "chat_account", lambda *_: ("officer@example.test", True))   # an admin's chat
    decide = {t.name: t for t in tools.make_report_tools("c1")}["submit_officer_decision"]
    out = json.loads(decide.invoke({"deal_id": "DL-1", "action": "approve"}))
    assert "not waiting" in out["error"]
    bad = json.loads(decide.invoke({"deal_id": "DL-1", "action": "override", "final_verdict": "MAYBE"}))
    assert "error" in bad


def test_open_tool_calls_get_a_stand_in_result():
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from app.workflows.chat_graph import close_open_tool_calls
    broken = [HumanMessage("q1"), AIMessage("", tool_calls=[{"id": "c1", "name": "ask_graph", "args": {}}]),
              HumanMessage("q2")]
    fixed = close_open_tool_calls(broken)
    assert isinstance(fixed[2], ToolMessage) and fixed[2].tool_call_id == "c1" and fixed[3].content == "q2"
    assert close_open_tool_calls(fixed) == fixed                     # already answered → unchanged
