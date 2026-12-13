"""Accounts and sign-in sessions (SQLite, storage/users.db).

Passwords are stored only as salted scrypt hashes. A session is a random token: the browser keeps it in an
HttpOnly cookie, the server keeps only its SHA-256. Accounts are created with scripts/manage_users.py (no sign-up).
Roles: 'admin' (officer: may approve or override reports) and 'user' (everything else).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request

from app.core.config import get_settings

ROLES = ("user", "admin")
COOKIE = "tg_session"
SESSION_HOURS = 12
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    email TEXT PRIMARY KEY, role TEXT NOT NULL, password_hash TEXT NOT NULL, created_at TEXT);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, email TEXT NOT NULL REFERENCES users(email) ON DELETE CASCADE,
    created_at TEXT, expires_at TEXT);
"""


def _now() -> datetime:
    return datetime.now(UTC)


def _db() -> sqlite3.Connection:
    path = get_settings().storage_dir / "users.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600)          # password hashes: owner-only file
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    return db


def normalize(email: str) -> str:
    return " ".join((email or "").split()).lower()


# ── passwords ───────────────────────────────────────────────────────────────
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                                dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


_DUMMY_HASH = hash_password(secrets.token_hex(8))   # same work for unknown emails (no timing hint)


# ── accounts ────────────────────────────────────────────────────────────────
def save_user(email: str, password: str, role: str) -> dict:
    """Create the account, or reset its password and role. Ends its open sessions."""
    email = normalize(email)
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if "@" not in email or len(password) < 6:
        raise ValueError("use an email address and a password of at least 6 characters")
    with _db() as db:
        db.execute("INSERT INTO users VALUES (?, ?, ?, ?) ON CONFLICT(email) DO UPDATE SET "
                   "role = excluded.role, password_hash = excluded.password_hash",
                   (email, role, hash_password(password), _now().isoformat(timespec="seconds")))
        db.execute("DELETE FROM sessions WHERE email = ?", (email,))
    return {"email": email, "role": role}


def get_user(email: str) -> dict | None:
    with _db() as db:
        row = db.execute("SELECT email, role FROM users WHERE email = ?", (normalize(email),)).fetchone()
    return dict(row) if row else None


def list_users() -> list[dict]:
    with _db() as db:
        return [dict(r) for r in db.execute("SELECT email, role, created_at FROM users ORDER BY email")]


def remove_user(email: str) -> bool:
    with _db() as db:
        db.execute("DELETE FROM sessions WHERE email = ?", (normalize(email),))
        return db.execute("DELETE FROM users WHERE email = ?", (normalize(email),)).rowcount > 0


def authenticate(email: str, password: str) -> dict | None:
    with _db() as db:
        row = db.execute("SELECT email, role, password_hash FROM users WHERE email = ?",
                         (normalize(email),)).fetchone()
    ok = verify_password(password, row["password_hash"] if row else _DUMMY_HASH)
    return {"email": row["email"], "role": row["role"]} if row and ok else None


# ── sessions ────────────────────────────────────────────────────────────────
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(email: str) -> str:
    token = secrets.token_urlsafe(32)
    now = _now()
    with _db() as db:
        db.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(),))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)",
                   (_token_hash(token), normalize(email), now.isoformat(),
                    (now + timedelta(hours=SESSION_HOURS)).isoformat()))
    return token


def session_user(token: str | None) -> dict | None:
    if not token:
        return None
    with _db() as db:
        row = db.execute("SELECT u.email, u.role, s.expires_at FROM sessions s JOIN users u ON u.email = s.email "
                         "WHERE s.token_hash = ?", (_token_hash(token),)).fetchone()
    if not row or row["expires_at"] < _now().isoformat():
        return None
    return {"email": row["email"], "role": row["role"]}


def end_session(token: str | None) -> None:
    if token:
        with _db() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


# ── FastAPI dependencies ────────────────────────────────────────────────────
def current_user(request: Request) -> dict:
    user = session_user(request.cookies.get(COOKIE))
    if user is None:
        raise HTTPException(401, "Please sign in.")
    return user


def require_admin(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "Only an admin can do this.")
    return user
