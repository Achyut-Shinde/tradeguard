"""Chat endpoints: create / list / reopen / delete chats, send a message, search past chats."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.chat import service, store
from app.core.llm import get_embeddings, llm_available

router = APIRouter(prefix="/chats", tags=["chat"])


class NewChat(BaseModel):
    title: str = ""
    deal_id: str = ""          # optional: discuss a screened deal


class Message(BaseModel):
    content: str


class Rename(BaseModel):
    title: str


def _need_llm() -> None:
    if not llm_available():
        raise HTTPException(503, "Chat needs an AI key in backend/.env.")


@router.post("")
def create(body: NewChat) -> dict:
    return store.create_chat(body.title, body.deal_id)


@router.get("")
def list_chats(limit: int = Query(100, le=500)) -> list[dict]:
    return store.list_chats(limit)


@router.get("/search")
def search(q: str = Query(min_length=2), limit: int = Query(5, le=20)) -> list[dict]:
    """Messages from all saved chats closest in meaning to the query."""
    _need_llm()
    return store.search(get_embeddings().embed_query(q), limit=limit)


@router.get("/{chat_id}")
def get(chat_id: str) -> dict:
    chat = store.get_chat(chat_id)
    if chat is None:
        raise HTTPException(404, "Unknown chat")
    memory = service.memory(chat_id) if llm_available() else {}
    return {**chat, "messages": store.messages(chat_id), "memory": memory}


@router.post("/{chat_id}/messages")
def send(chat_id: str, body: Message) -> dict:
    _need_llm()
    if not body.content.strip():
        raise HTTPException(422, "Empty message")
    try:
        return service.send(chat_id, body.content.strip())
    except KeyError:
        raise HTTPException(404, "Unknown chat") from None


@router.patch("/{chat_id}")
def rename(chat_id: str, body: Rename) -> dict:
    if store.get_chat(chat_id) is None:
        raise HTTPException(404, "Unknown chat")
    store.rename_chat(chat_id, body.title)
    return store.get_chat(chat_id)


@router.delete("/{chat_id}")
def delete(chat_id: str) -> dict:
    if not store.delete_chat(chat_id):
        raise HTTPException(404, "Unknown chat")
    return {"deleted": chat_id}
