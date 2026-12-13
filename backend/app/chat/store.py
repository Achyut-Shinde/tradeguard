"""Saved chats (SQLite, storage/chats.db): every chat and message is kept so it can be reopened later.

Messages also get an embedding so the assistant can recall related past conversations by meaning.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime

import numpy as np

from app.core.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY, title TEXT, deal_id TEXT, created_at TEXT, updated_at TEXT, owner TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,
    role TEXT, content TEXT, tools TEXT, created_at TEXT, embedding TEXT, attachments TEXT);
CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat_id, id);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _db() -> sqlite3.Connection:
    path = get_settings().storage_dir / "chats.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    if "attachments" not in {r["name"] for r in db.execute("PRAGMA table_info(messages)")}:
        db.execute("ALTER TABLE messages ADD COLUMN attachments TEXT")   # older chats.db
    if "owner" not in {r["name"] for r in db.execute("PRAGMA table_info(chats)")}:
        db.execute("ALTER TABLE chats ADD COLUMN owner TEXT DEFAULT ''")   # chats from before sign-in
    return db


def _visible(owner: str | None, is_admin: bool) -> tuple[str, tuple]:
    """SQL filter for the chats an account may see: its own (admins also see chats from before sign-in)."""
    if owner is None:
        return "1 = 1", ()
    return ("(c.owner = ? OR (c.owner = '' AND ?))", (owner, int(is_admin)))


def create_chat(title: str = "", deal_id: str = "", owner: str = "") -> dict:
    chat = {"id": "chat-" + uuid.uuid4().hex[:10], "title": title or "New chat", "deal_id": deal_id or "",
            "created_at": _now(), "updated_at": _now(), "owner": owner}
    with _db() as db:
        db.execute("INSERT INTO chats (id, title, deal_id, created_at, updated_at, owner) "
                   "VALUES (:id, :title, :deal_id, :created_at, :updated_at, :owner)", chat)
    return chat


def can_see(chat: dict, owner: str, is_admin: bool) -> bool:
    return chat.get("owner", "") == owner or (not chat.get("owner") and is_admin)


def get_chat(chat_id: str) -> dict | None:
    with _db() as db:
        row = db.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
    return dict(row) if row else None


def list_chats(limit: int = 100, owner: str | None = None, is_admin: bool = False) -> list[dict]:
    where, args = _visible(owner, is_admin)
    with _db() as db:
        rows = db.execute(f"""SELECT c.*, (SELECT count(*) FROM messages m WHERE m.chat_id = c.id) AS messages
                              FROM chats c WHERE {where} ORDER BY updated_at DESC LIMIT ?""",
                          (*args, limit)).fetchall()
    return [dict(r) for r in rows]


def rename_chat(chat_id: str, title: str) -> None:
    with _db() as db:
        db.execute("UPDATE chats SET title = ?, updated_at = ? WHERE id = ?", (title[:120], _now(), chat_id))


def delete_chat(chat_id: str) -> bool:
    with _db() as db:
        db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
        return db.execute("DELETE FROM chats WHERE id = ?", (chat_id,)).rowcount > 0


def set_deal(chat_id: str, deal_id: str) -> None:
    with _db() as db:
        db.execute("UPDATE chats SET deal_id = ?, updated_at = ? WHERE id = ?", (deal_id, _now(), chat_id))


def add_message(chat_id: str, role: str, content: str, tools: list[str] | None = None,
                embedding: list[float] | None = None, attachments: list[dict] | None = None) -> int:
    with _db() as db:
        cur = db.execute("INSERT INTO messages (chat_id, role, content, tools, created_at, embedding, attachments) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (chat_id, role, content, json.dumps(tools or []), _now(),
                          json.dumps(embedding) if embedding else None, json.dumps(attachments or [])))
        db.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (_now(), chat_id))
        return cur.lastrowid


def messages(chat_id: str) -> list[dict]:
    with _db() as db:
        rows = db.execute("SELECT id, role, content, tools, created_at, attachments FROM messages "
                          "WHERE chat_id = ? ORDER BY id", (chat_id,)).fetchall()
    return [dict(r, tools=json.loads(r["tools"] or "[]"), attachments=json.loads(r["attachments"] or "[]"))
            for r in rows]


def search(query_vector: list[float], exclude_chat: str = "", limit: int = 5, min_score: float = 0.3,
           owner: str | None = None, is_admin: bool = False) -> list[dict]:
    """Messages from saved chats most similar in meaning to the query (cosine similarity), limited to the
    chats the account may see."""
    where, args = _visible(owner, is_admin)
    with _db() as db:
        rows = db.execute(f"""SELECT m.id, m.chat_id, m.role, m.content, m.created_at, m.embedding, c.title
                              FROM messages m JOIN chats c ON c.id = m.chat_id
                              WHERE m.embedding IS NOT NULL AND m.chat_id != ? AND {where}""",
                          (exclude_chat, *args)).fetchall()
    if not rows:
        return []
    matrix = np.array([json.loads(r["embedding"]) for r in rows], dtype=np.float32)
    q = np.array(query_vector, dtype=np.float32)
    scores = matrix @ q / (np.linalg.norm(matrix, axis=1) * np.linalg.norm(q) + 1e-9)
    order = np.argsort(-scores)[:limit]
    return [{"chat_id": rows[i]["chat_id"], "chat_title": rows[i]["title"], "role": rows[i]["role"],
             "content": rows[i]["content"][:600], "created_at": rows[i]["created_at"],
             "score": round(float(scores[i]), 3)} for i in order if scores[i] >= min_score]
