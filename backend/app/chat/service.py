"""One chat turn: save the user message, run the chat workflow, save the reply (both with embeddings)."""
from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage

from app.chat import store
from app.chat.tools import REPORT_TOOLS
from app.core.llm import get_embeddings
from app.guardrails import MAX_INPUT_CHARS, check_input, scrub_output
from app.guardrails.checks import clean
from app.workflows.chat_graph import compile_chat_workflow

log = logging.getLogger(__name__)
RECURSION_LIMIT = 16   # max agent/tool steps per turn


def _config(chat_id: str) -> dict:
    return {"configurable": {"thread_id": f"chat:{chat_id}"}, "recursion_limit": RECURSION_LIMIT}


TOOL_STATUS = {   # what the user sees while a tool runs (no internal names)
    "screen_supplier": "Screening the supplier",
    "search_entities": "Searching records",
    "entity_details": "Reading the record",
    "ownership_chain": "Tracing ownership",
    "ask_graph": "Searching the ownership network",
    "past_case_lessons": "Checking past cases",
    "recall_past_chats": "Looking through earlier conversations",
    "create_screening_report": "Preparing your report",
    "submit_officer_decision": "Recording your decision",
    "report_status": "Checking the report",
}


def _history(flow, chat_id: str) -> list:
    try:
        return flow.get_state(_config(chat_id)).values.get("messages", [])
    except Exception:  # noqa: BLE001
        return []


def _text(content) -> str:
    if isinstance(content, list):   # some models return content blocks
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict))
    return content or ""


def _finish(chat: dict, text: str, answer: str, turn_tools: list, state: dict | None, started: float) -> dict:
    """Save both messages (with embeddings), auto-title the chat, and return the turn result."""
    chat_id = chat["id"]
    answer = scrub_output(answer) or "Sorry, I could not produce an answer."
    tools = sorted({m.name for m in turn_tools})
    reports = report_attachments(turn_tools)
    try:
        user_vec, reply_vec = get_embeddings().embed_documents([text, answer])
    except Exception:  # noqa: BLE001 - saving the chat matters more than the embedding
        user_vec = reply_vec = None
    store.add_message(chat_id, "user", text, embedding=user_vec)
    message_id = store.add_message(chat_id, "assistant", answer, tools=tools, embedding=reply_vec,
                                   attachments=reports)
    title = chat["title"]
    if title == "New chat":
        title = make_title(text)
        store.rename_chat(chat_id, title)
    return {"chat_id": chat_id, "answer": answer, "tools_used": tools, "reports": reports, "title": title,
            "message_id": message_id, "memory_summary": (state or {}).get("summary", ""),
            "seconds": round(time.monotonic() - started, 1)}


def make_title(text: str) -> str:
    first = " ".join(text.strip().split())
    return first if len(first) <= 60 else first[:57].rsplit(" ", 1)[0] + "…"


def _turn_tools(messages: list) -> list:
    last_user = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)
    return [m for m in messages[last_user:] if isinstance(m, ToolMessage)]


def send(chat_id: str, text: str, use_scope: bool = True, actor: dict | None = None) -> dict:
    chat = store.get_chat(chat_id)
    if chat is None:
        raise KeyError(chat_id)
    started = time.monotonic()
    flow = compile_chat_workflow(chat_id, actor=actor)
    guard = check_input(text, _history(flow, chat_id), use_scope=use_scope)
    if not guard.allowed:
        return _finish(chat, clean(text)[:MAX_INPUT_CHARS] or text, guard.text, [], None, started)
    state = flow.invoke({"messages": [HumanMessage(guard.text)], "chat_id": chat_id, "deal_id": chat["deal_id"]},
                        _config(chat_id))
    reply = next((m for m in reversed(state["messages"]) if isinstance(m, AIMessage) and m.content), None)
    answer = _text(reply.content).strip() if reply else ""
    return _finish(chat, guard.text, answer, _turn_tools(state["messages"]), state, started)


def stream(chat_id: str, text: str, use_scope: bool = True, actor: dict | None = None) -> Iterator[dict]:
    """Same as send(), but yields events while it works:
    status (a step the user can understand), token (answer text), report, done, error."""
    chat = store.get_chat(chat_id)
    if chat is None:
        yield {"type": "error", "message": "This conversation no longer exists."}
        return
    started = time.monotonic()
    yield {"type": "status", "label": "Reading your question"}
    try:
        flow = compile_chat_workflow(chat_id, actor=actor)
        guard = check_input(text, _history(flow, chat_id), use_scope=use_scope)
        if not guard.allowed:
            result = _finish(chat, clean(text)[:MAX_INPUT_CHARS] or text, guard.text, [], None, started)
            yield {"type": "token", "text": result["answer"]}
            yield {"type": "done", "message_id": result["message_id"], "title": result["title"],
                   "answer": result["answer"]}
            return
        yield {"type": "status", "label": "Thinking"}
        inputs = {"messages": [HumanMessage(guard.text)], "chat_id": chat_id, "deal_id": chat["deal_id"]}
        for mode, chunk in flow.stream(inputs, _config(chat_id), stream_mode=["messages", "updates"]):
            if mode == "messages":
                message, meta = chunk
                if meta.get("langgraph_node") == "agent" and isinstance(message, AIMessageChunk):
                    piece = _text(message.content)
                    if piece and not message.tool_call_chunks:
                        yield {"type": "token", "text": piece}
            elif mode == "updates":
                for node, update in (chunk or {}).items():
                    for m in (update or {}).get("messages", []) if isinstance(update, dict) else []:
                        if node == "agent" and isinstance(m, AIMessage) and m.tool_calls:
                            for call in m.tool_calls:
                                yield {"type": "status", "label": TOOL_STATUS.get(call["name"], "Checking records")}
                        if node == "tools" and isinstance(m, ToolMessage):
                            for ref in report_attachments([m]):
                                yield {"type": "report", "report": ref}
        state = flow.get_state(_config(chat_id)).values
        messages = state.get("messages", [])
        reply = next((m for m in reversed(messages) if isinstance(m, AIMessage) and m.content), None)
        answer = _text(reply.content).strip() if reply else ""
        result = _finish(chat, guard.text, answer, _turn_tools(messages), state, started)
        yield {"type": "done", "message_id": result["message_id"], "title": result["title"],
               "answer": result["answer"]}
    except Exception:  # noqa: BLE001 - never leak internals to the browser
        log.exception("chat stream failed for %s", chat_id)
        yield {"type": "error", "message": "Something went wrong while answering. Please try again."}


def report_attachments(tool_messages: list) -> list[dict]:
    """Reports created or decided in this turn (deal ID + status), for download buttons under the reply."""
    found: dict[str, dict] = {}
    for m in tool_messages:
        if m.name in REPORT_TOOLS:
            try:
                data = json.loads(m.content)
            except (TypeError, ValueError):
                continue
            if isinstance(data, dict) and data.get("deal_id"):
                found[data["deal_id"]] = {"deal_id": data["deal_id"], "status": data.get("status"),
                                          "verdict": data.get("final_verdict") or data.get("verdict")}
    return list(found.values())


def memory(chat_id: str) -> dict:
    """What the assistant currently remembers for a chat (summary + number of live messages)."""
    state = compile_chat_workflow(chat_id).get_state(_config(chat_id)).values
    return {"summary": state.get("summary", ""), "messages_in_context": len(state.get("messages", []))}
