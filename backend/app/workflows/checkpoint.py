"""One SQLite checkpointer for all LangGraph workflows (lets a paused run resume later)."""
import sqlite3
from functools import lru_cache

from langgraph.checkpoint.sqlite import SqliteSaver

from app.core.config import get_settings


@lru_cache
def get_checkpointer() -> SqliteSaver:
    path = get_settings().storage_dir / "checkpoints.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(path, check_same_thread=False))
