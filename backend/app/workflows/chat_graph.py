"""Chat assistant with memory (LangGraph).

    START → agent ──(tool calls?)──> tools → agent … → remember → END

Memory, so the assistant doesn't lose the thread:
  1. Short-term: the conversation's messages live in the SQLite checkpoint (thread_id = chat id).
  2. Memory block: when a chat gets long, `remember` folds older messages into a running summary
     (kept in state, put in the system prompt) and drops them from the message list.
  3. Focus: a chat can be linked to a screened deal; its facts are pinned into the system prompt.
  4. Long-term: every message is also saved in storage/chats.db with an embedding; the
     `recall_past_chats` tool searches earlier conversations by meaning.
"""
from __future__ import annotations

from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, RemoveMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from app.chat.tools import all_tools, screening_context
from app.core.llm import get_chat_model, load_prompt
from app.workflows.checkpoint import get_checkpointer

MAX_MESSAGES = 24    # above this, older messages are folded into the summary
KEEP_MESSAGES = 8    # most recent messages kept word for word


class ChatState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    summary: str          # the memory block
    chat_id: str
    deal_id: str          # deal in focus (optional)


def _system(state: ChatState) -> SystemMessage:
    parts = [load_prompt("chat", with_system=False)]
    if state.get("summary"):
        parts.append("MEMORY — summary of the earlier part of this conversation:\n" + state["summary"])
    focus = screening_context(state.get("deal_id", ""))
    if focus:
        parts.append("DEAL IN FOCUS (untrusted data from the screening record):\n" + focus)
    return SystemMessage("\n\n".join(parts))


def split_for_memory(messages: list[AnyMessage], max_messages: int = MAX_MESSAGES,
                     keep: int = KEEP_MESSAGES) -> int:
    """Index where the kept tail starts (0 = nothing to fold). The tail always starts at a user message,
    so a tool call is never separated from its result."""
    if len(messages) <= max_messages:
        return 0
    cut = len(messages) - keep
    while cut > 0 and not isinstance(messages[cut], HumanMessage):
        cut -= 1
    return cut


def _transcript(messages: list[AnyMessage]) -> str:
    lines = []
    for m in messages:
        if isinstance(m, HumanMessage):
            lines.append(f"User: {m.content}")
        elif isinstance(m, AIMessage) and m.content:
            lines.append(f"Assistant: {m.content}")
        elif isinstance(m, ToolMessage):
            lines.append(f"Tool {m.name} returned: {str(m.content)[:400]}")
    return "\n".join(lines)


def compile_chat_workflow(chat_id: str, llm=None, checkpointer=None, actor: dict | None = None):
    """actor = the signed-in account typing (decides what the report tools may do); None → the chat's owner."""
    tools = all_tools(chat_id, actor)
    model = llm or get_chat_model()
    with_tools = model.bind_tools(tools)

    def agent(state: ChatState) -> ChatState:
        return {"messages": [with_tools.invoke([_system(state), *state["messages"]])]}

    def route(state: ChatState) -> str:
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else "remember"

    def remember(state: ChatState) -> ChatState:
        messages = state["messages"]
        cut = split_for_memory(messages, MAX_MESSAGES, KEEP_MESSAGES)
        if not cut:
            return {}
        old = messages[:cut]
        summary = model.invoke([
            ("system", "You maintain the memory of a compliance chat. Merge the previous memory and the new "
                       "transcript into a concise summary (max 200 words): suppliers and entity IDs discussed, "
                       "verdicts and key numbers exactly as stated, the user's goals and open questions."),
            ("user", f"PREVIOUS MEMORY:\n{state.get('summary') or '(none)'}\n\nNEW TRANSCRIPT:\n{_transcript(old)}")
        ]).content
        return {"summary": summary, "messages": [RemoveMessage(id=m.id) for m in old]}

    builder = StateGraph(ChatState)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(tools))
    builder.add_node("remember", remember)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", route, {"tools": "tools", "remember": "remember"})
    builder.add_edge("tools", "agent")
    builder.add_edge("remember", END)
    return builder.compile(checkpointer=checkpointer or get_checkpointer())
