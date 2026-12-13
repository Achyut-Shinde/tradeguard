"""LangGraph flow for past-case memory: extract lessons → pause for officer approval → apply.

    START → extract → review (interrupt) → apply → END

`review` pauses the run. Resume with Command(resume={"approve": [pattern ids], "approver": "name"}).
Mirrors the reference project's workflows/offline.py.
"""
from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.core.config import get_settings
from app.core.llm import get_chat_model, get_embeddings, llm_available
from app.core.neo4j import get_driver
from app.indexing import past_cases
from app.workflows.checkpoint import get_checkpointer


class HistoryState(TypedDict, total=False):
    results: list[dict]          # per memo: case_id, patterns stored, rejected, extracted_by, error
    approved: list[str]
    approver: str
    embedded: int


def extract(state: HistoryState, llm=None) -> HistoryState:
    memos = past_cases.load_memos(get_settings().data_dir / "synthetic" / "past_cases")
    use_llm = llm is not None or llm_available()
    llm = llm or (get_chat_model() if use_llm else None)
    results = []
    for memo in memos:
        try:
            if use_llm:
                patterns, by = past_cases.extract_with_llm(memo, llm), f"llm:{getattr(llm, 'model_name', 'llm')}"
            else:
                patterns, by = past_cases.extract_from_lesson_section(memo), "memo_lesson_parser"
            patterns, rejected = past_cases.verified(memo, patterns)
            stored = past_cases.store(get_driver(), memo, patterns, by)
            results.append({"case_id": memo["case_id"], "patterns": [p.id for p in stored],
                            "rejected_bad_quote": rejected, "extracted_by": by, "error": ""})
        except Exception as exc:  # noqa: BLE001 - one bad memo must not stop the others
            results.append({"case_id": memo["case_id"], "patterns": [], "rejected_bad_quote": 0,
                            "extracted_by": "", "error": f"{type(exc).__name__}: {exc}"})
    return {"results": results}


def review(state: HistoryState) -> HistoryState:
    answer = interrupt({"message": "Approve the lessons that may be used in screening (silver → gold).",
                        "silver_patterns": past_cases.list_patterns("silver")})
    answer = answer or {}
    return {"approved": list(answer.get("approve", [])), "approver": answer.get("approver", "officer")}


def apply(state: HistoryState) -> HistoryState:
    driver = get_driver()
    past_cases.approve(driver, state.get("approved", []), state.get("approver", "officer"))
    embedded = past_cases.embed_gold_patterns(driver, get_embeddings()) if llm_available() else 0
    return {"embedded": embedded}


def compile_history_workflow(llm=None, checkpointer=None):
    builder = StateGraph(HistoryState)
    builder.add_node("extract", lambda s: extract(s, llm))
    builder.add_node("review", review)
    builder.add_node("apply", apply)
    builder.add_edge(START, "extract")
    builder.add_edge("extract", "review")
    builder.add_edge("review", "apply")
    builder.add_edge("apply", END)
    return builder.compile(checkpointer=checkpointer or get_checkpointer())
