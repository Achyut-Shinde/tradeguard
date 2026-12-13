"""Past-case memory and text → graph, with a fake LLM (no OpenAI calls)."""
from app.core.config import get_settings
from app.indexing import past_cases
from app.schemas.memory import ExtractedPattern, ExtractedPatternSet
from tests.fakes import FakeLLM

MEMO_DIR = get_settings().data_dir / "synthetic" / "past_cases"


def test_ten_synthetic_memos_load_with_decisions():
    memos = past_cases.load_memos(MEMO_DIR)
    assert len(memos) == 10
    assert {m["decision"] for m in memos} == {"BLOCKED", "ESCALATED", "CLEARED"}
    assert all("SYNTHETIC" in m["text"] for m in memos)


def test_fallback_parser_reads_lesson_and_signals():
    memo = past_cases.load_memos(MEMO_DIR)[0]
    [pattern] = past_cases.extract_from_lesson_section(memo)
    assert pattern.signals == ["ofac_50_rule", "multi_level_chain"] and pattern.recommended_action == "block"


def test_llm_extraction_keeps_only_patterns_quoted_from_the_memo():
    memo = past_cases.load_memos(MEMO_DIR)[1]
    good = ExtractedPattern(title="Unknown share", lesson="Hold payment.", signals=["share_unknown"],
                            recommended_action="escalate",
                            evidence_quote="A refusal to state ownership is itself a warning sign.")
    invented = good.model_copy(update={"evidence_quote": "The supplier was owned by Gazprom."})
    llm = FakeLLM(ExtractedPatternSet=ExtractedPatternSet(patterns=[good, invented]))
    kept, rejected = past_cases.verified(memo, past_cases.extract_with_llm(memo, llm))
    assert kept == [good] and rejected == 1
    system_prompt = llm.calls[0][1][0][1]
    assert "untrusted" in system_prompt.lower()


def test_text_to_graph_drops_links_with_invented_quotes(monkeypatch, tmp_path):
    from app.indexing import text_to_graph
    from app.schemas.memory import SuggestedLink, SuggestedLinkSet

    monkeypatch.setattr(get_settings(), "storage_dir", tmp_path)
    entity = {"id": "x", "name": "Tanker A", "description": "The tanker belongs to the fleet of Kontur SPB LLC."}
    links = SuggestedLinkSet(links=[
        SuggestedLink(relation="OPERATED_BY", object_name="Kontur SPB LLC", quote="belongs to the fleet of Kontur SPB LLC"),
        SuggestedLink(relation="OWNED_BY", object_name="Gazprom", quote="owned by Gazprom")])
    monkeypatch.setattr(text_to_graph, "select_descriptions", lambda limit: [entity])
    monkeypatch.setattr(text_to_graph, "resolve", lambda name, self_id: "kontur-id")

    class Driver:
        rows = None
        def execute_query(self, query, rows):
            Driver.rows = rows

    stats = text_to_graph.run(Driver(), FakeLLM(SuggestedLinkSet=links), "fake-llm", limit=1)
    assert stats["bad_quote"] == 1 and stats["written"] == 1
    assert Driver.rows[0]["relation"] == "OPERATED_BY"
