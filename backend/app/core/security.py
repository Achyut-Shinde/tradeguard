"""HTTP security for the web API: security headers, per-IP rate limits, safe errors, ID validation."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

log = logging.getLogger(__name__)

SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,99}$")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
}
DOCS_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
            "frame-ancestors 'none'")


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        for key, value in SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        if request.url.path in ("/docs", "/redoc"):
            response.headers["Content-Security-Policy"] = DOCS_CSP
        response.headers.setdefault("Cache-Control", "no-store")
        return response


class RateLimiter:
    """Sliding-window limit per client and bucket (in memory; use a shared store such as Redis when scaled out)."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, bucket: str, limit: int, window: float = 60.0, record: bool = True) -> None:
        """Raise 429 when the window is full; otherwise count this hit (unless record=False)."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[(key, bucket)]
            while hits and now - hits[0] > window:
                hits.popleft()
            if len(hits) >= limit:
                retry = int(window - (now - hits[0])) + 1
                raise HTTPException(429, "Too many requests. Please wait a moment and try again.",
                                    headers={"Retry-After": str(retry)})
            if record:
                hits.append(now)

    def release(self, key: str, bucket: str) -> None:
        """Give back the newest hit (e.g. a sign-in reserved as a failure turned out to succeed)."""
        with self._lock:
            hits = self._hits[(key, bucket)]
            if hits:
                hits.pop()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
LIMITS = {"chat": 20, "read": 120, "graph": 60, "report": 10, "login": 10, "login_failures": 30}


LOOPBACK = {"127.0.0.1", "::1"}


def client_key(request: Request) -> str:
    """The caller's IP. X-Real-IP is used only when TRUST_PROXY is on (nginx overwrites it) and the request
    comes from loopback; otherwise a client could send the header itself."""
    from app.core.config import get_settings
    host = request.client.host if request.client else "unknown"
    real = request.headers.get("x-real-ip", "").strip()
    return real if get_settings().trust_proxy and host in LOOPBACK and real else host


def rate_limit(bucket: str):
    """FastAPI dependency: Depends(rate_limit('chat'))."""
    def dependency(request: Request) -> None:
        limiter.check(client_key(request), bucket, LIMITS[bucket])
    return dependency


def safe_id(value: str, what: str = "ID") -> str:
    if not SAFE_ID.match(value or ""):
        raise HTTPException(400, f"Invalid {what}.")
    return value


async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    """Log the details server-side; give the browser a plain message only."""
    log.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse({"detail": "Something went wrong. Please try again."}, status_code=500)
