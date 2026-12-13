"""Phase 4: past-case memory and text → graph.

Run from backend/:
    uv run python -m scripts.build_memory memory            # extract lessons, then pause for approval
    uv run python -m scripts.build_memory approve --all      # approve every silver lesson (demo)
    uv run python -m scripts.build_memory approve CASE-2024-001-P1 CASE-2024-002-P1
    uv run python -m scripts.build_memory text --limit 200   # text → graph (needs an AI key)
"""
import argparse
import json

from langgraph.types import Command

from app.core.llm import get_chat_model, llm_available
from app.core.neo4j import get_driver
from app.indexing import past_cases, text_to_graph
from app.workflows.history_graph import compile_history_workflow

THREAD = {"configurable": {"thread_id": "history-memos"}}


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("memory")
    approve = sub.add_parser("approve")
    approve.add_argument("ids", nargs="*")
    approve.add_argument("--all", action="store_true")
    approve.add_argument("--approver", default="demo-officer")
    text = sub.add_parser("text")
    text.add_argument("--limit", type=int, default=200)
    args = parser.parse_args()

    if args.cmd == "memory":
        flow = compile_history_workflow()
        state = flow.invoke({}, THREAD)
        print(json.dumps(state.get("results", []), indent=2))
        print(f"\nPaused for approval. {len(past_cases.list_patterns('silver'))} silver lesson(s) waiting.")
    elif args.cmd == "approve":
        ids = [p["id"] for p in past_cases.list_patterns("silver")] if args.all else args.ids
        flow = compile_history_workflow()
        if flow.get_state(THREAD).next:   # a paused run exists → resume it
            state = flow.invoke(Command(resume={"approve": ids, "approver": args.approver}), THREAD)
            print(f"Approved {len(ids)}; embedded {state.get('embedded', 0)}.")
        else:
            print(f"Approved {past_cases.approve(get_driver(), ids, args.approver)}.")
    elif args.cmd == "text":
        if not llm_available():
            print("Skipped: no AI key is set in backend/.env (text → graph needs the LLM).")
            return
        llm = get_chat_model()
        print(json.dumps(text_to_graph.run(get_driver(), llm, llm.model_name, args.limit), indent=2))


if __name__ == "__main__":
    main()
