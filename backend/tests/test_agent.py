"""Agent tests: validators, Cypher guard, and the full LangGraph flow with a fake LLM."""
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.checks.validators import validate_findings
from app.retrieval.graph_qa import UnsafeCypher, check_cypher
from app.schemas.findings import Critique, Finding, FindingSet
from tests.conftest import needs_neo4j
from tests.fakes import FakeLLM


def test_validator_rejects_unknown_ids_and_invented_percentages():
    findings = [{"id": "F1", "title": "ok", "explanation": "Blocked owners hold 55% (threshold 50%).",
                 "evidence_ids": ["E1"]},
                {"id": "F2", "title": "bad", "explanation": "Owner holds 45%.", "evidence_ids": ["ghost"]}]
    issues = validate_findings(findings, ids={"E1"}, numbers={"55", "50"})
    assert "F1" not in issues
    assert any("ghost" in p for p in issues["F2"]) and any("45%" in p for p in issues["F2"])


@pytest.mark.parametrize("query", [
    "MATCH (n) DETACH DELETE n",
    "MATCH (n) SET n.x = 1 RETURN n",
    "CALL dbms.components()",
    "MATCH (a) RETURN a; MATCH (b) DELETE b",
    "MATCH p=(a)-[:OWNS*]->(b) RETURN p",
])
def test_cypher_guard_blocks_writes_and_unbounded_paths(query):
    with pytest.raises(UnsafeCypher):
        check_cypher(query)


def test_cypher_guard_adds_limit_and_allows_reads():
    safe = check_cypher("MATCH (e:Entity) WHERE e.name CONTAINS 'Set' RETURN e.name")
    assert safe.endswith("LIMIT 25")


@needs_neo4j
def test_full_flow_retries_bad_draft_then_pauses_and_saves(monkeypatch, tmp_path):
    from app.core.config import get_settings
    from app.core.neo4j import run_read
    from app.workflows.screening_graph import compile_screening_workflow

    monkeypatch.setattr(get_settings(), "storage_dir", tmp_path)
    row = run_read("MATCH (e:Entity:Company) WHERE e.us50_status='BLOCKED' AND e.us50_level=1 "
                   "AND NOT e.is_sanctioned RETURN e.id AS id, e.name AS n LIMIT 1")[0]

    drafts = iter([
        FindingSet(findings=[Finding(id="F1", topic="ownership_and_control", type="risk_flag", title="Made up",
                                     explanation="Owner holds 12.34%.", evidence_ids=["invented-id"],
                                     materiality="High")], summary="bad"),
        FindingSet(findings=[Finding(id="F1", topic="ownership_and_control", type="risk_flag", title="Blocked",
                                     explanation="Blocked owners hold more than 50%.", evidence_ids=[row["id"]],
                                     materiality="High")], open_questions=["Q?"], summary="good"),
    ])
    llm = FakeLLM(FindingSet=lambda _: next(drafts), Critique=Critique(issues=[], revision_instructions=[]))
    flow = compile_screening_workflow(llm=llm, checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t1"}}

    paused = flow.invoke({"deal": {"supplier_name": row["n"]}, "entity_id": row["id"]}, cfg)
    review = paused["__interrupt__"][0].value
    assert review["verdict"]["verdict"] == "BLOCKED"
    assert [f["title"] for f in review["findings"]] == ["Blocked"]        # bad draft was retried
    assert sum(1 for name, _ in llm.calls if name == "FindingSet") == 2

    again = flow.invoke(Command(resume={"action": "override", "final_verdict": "CLEAR"}), cfg)
    assert "reason" in again["__interrupt__"][0].value["error"]          # override needs a reason → asks again

    final = flow.invoke(Command(resume={"action": "override", "final_verdict": "REVIEW",
                                        "reason": "Licence under review", "officer": "test"}), cfg)
    assert final["final_verdict"] == "REVIEW"
    assert all((tmp_path / "reports").glob("*.pdf"))
