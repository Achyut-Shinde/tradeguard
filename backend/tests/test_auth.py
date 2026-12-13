"""Sign-in, sessions, roles and per-account chats (no OpenAI, no Neo4j)."""
import pytest
from fastapi.testclient import TestClient

from app.core import auth


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    from app.core.config import get_settings
    from app.core.security import limiter
    from app.main import app
    monkeypatch.setattr(get_settings(), "storage_dir", tmp_path)
    limiter.reset()
    auth.save_user("analyst@example.test", "test-pass-1", "user")
    auth.save_user("officer@example.test", "test-pass-2", "admin")
    return app


def signed_in(app, email, password):
    client = TestClient(app)
    r = client.post("/web/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return client


def test_password_hash_roundtrip():
    stored = auth.hash_password("s3cret!")
    assert stored.startswith("scrypt$") and "s3cret" not in stored
    assert auth.verify_password("s3cret!", stored) and not auth.verify_password("wrong", stored)
    assert not auth.verify_password("x", "garbage")


def test_everything_needs_a_session(app_client):
    client = TestClient(app_client)
    for path in ("/web/chats", "/web/health", "/web/graph/search?q=ab", "/web/auth/me", "/screen/batch"):
        assert client.get(path).status_code in (401, 405), path
    assert client.post("/web/chats").status_code == 401


def test_login_logout_and_bad_password(app_client):
    client = TestClient(app_client)
    bad = client.post("/web/auth/login", json={"email": "analyst@example.test", "password": "nope"})
    assert bad.status_code == 401 and bad.json()["detail"] == "Email or password is incorrect."
    unknown = client.post("/web/auth/login", json={"email": "nobody@example.test", "password": "nope"})
    assert unknown.json()["detail"] == bad.json()["detail"]          # no hint which part was wrong
    r = client.post("/web/auth/login", json={"email": "  Analyst@Example.test ", "password": "test-pass-1"})
    assert r.json() == {"email": "analyst@example.test", "role": "user"}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/web/auth/me").json()["role"] == "user"
    client.post("/web/auth/logout")
    assert client.get("/web/auth/me").status_code == 401


def test_password_reset_ends_sessions(app_client):
    client = signed_in(app_client, "analyst@example.test", "test-pass-1")
    auth.save_user("analyst@example.test", "new-pass-9", "user")
    assert client.get("/web/auth/me").status_code == 401


def test_login_is_rate_limited(app_client):
    client = TestClient(app_client)
    codes = [client.post("/web/auth/login", json={"email": "x@example.test", "password": "bad"}).status_code
             for _ in range(12)]
    assert codes[-1] == 429


def test_admin_sees_every_chat_user_sees_own(app_client):
    analyst = signed_in(app_client, "analyst@example.test", "test-pass-1")
    officer = signed_in(app_client, "officer@example.test", "test-pass-2")
    mine = analyst.post("/web/chats").json()
    theirs = officer.post("/web/chats").json()
    assert mine["owner"] == "analyst@example.test"
    assert [c["id"] for c in analyst.get("/web/chats").json()] == [mine["id"]]       # user: own chats only
    assert analyst.get(f"/web/chats/{theirs['id']}").status_code == 404
    assert {c["id"] for c in officer.get("/web/chats").json()} == {mine["id"], theirs["id"]}   # admin: all
    assert officer.get(f"/web/chats/{mine['id']}").status_code == 200


def test_same_user_account_shares_chats(app_client):
    person_a = signed_in(app_client, "analyst@example.test", "test-pass-1")
    chat = person_a.post("/web/chats").json()
    person_a.post("/web/auth/logout")
    person_b = signed_in(app_client, "analyst@example.test", "test-pass-1")
    assert [c["id"] for c in person_b.get("/web/chats").json()] == [chat["id"]]


def test_only_admin_decides(app_client):
    analyst = signed_in(app_client, "analyst@example.test", "test-pass-1")
    r = analyst.post("/web/reports/DL-NOPE/decision", json={"action": "approve"})
    assert r.status_code == 403
    officer = signed_in(app_client, "officer@example.test", "test-pass-2")
    assert officer.post("/web/reports/DL-NOPE/decision", json={"action": "approve"}).status_code == 404


def test_assistant_decision_tool_checks_who_is_typing(app_client, monkeypatch):
    from app.chat import store
    from app.chat.tools import make_report_tools
    from app.workflows import screening_service
    seen = {}
    monkeypatch.setattr(screening_service, "decide", lambda deal, d: seen.update(officer=d.officer) or
                        {"thread_id": deal, "status": "done", "verdict": {}})
    chat = store.create_chat(owner="analyst@example.test")          # a user's chat…
    as_owner = {t.name: t for t in make_report_tools(chat["id"])}["submit_officer_decision"]
    assert "Only an admin" in as_owner.invoke({"deal_id": "DL-1", "action": "approve"})
    admin = {"email": "officer@example.test", "role": "admin"}       # …where the admin types "approve":
    as_admin = {t.name: t for t in make_report_tools(chat["id"], admin)}["submit_officer_decision"]
    out = as_admin.invoke({"deal_id": "DL-1", "action": "approve"})   # another account's text → button only
    assert "Use the Approve" in out and "officer" not in seen
    own = store.create_chat(owner="officer@example.test")             # the admin's own chat: allowed
    in_own = {t.name: t for t in make_report_tools(own["id"], admin)}["submit_officer_decision"]
    in_own.invoke({"deal_id": "DL-1", "action": "approve"})
    assert seen["officer"] == "officer@example.test (via assistant)"
    user = {"email": "analyst@example.test", "role": "user"}
    as_user = {t.name: t for t in make_report_tools(chat["id"], user)}["submit_officer_decision"]
    assert "Only an admin" in as_user.invoke({"deal_id": "DL-1", "action": "approve"})


def test_internal_api_is_admin_only(app_client):
    analyst = signed_in(app_client, "analyst@example.test", "test-pass-1")
    assert analyst.get("/chats").status_code == 403


def test_spoofed_ip_header_gives_no_extra_tries(app_client):
    client = TestClient(app_client)          # TRUST_PROXY is off: the header is ignored
    codes = [client.post("/web/auth/login", json={"email": "officer@example.test", "password": "bad"},
                         headers={"X-Real-IP": f"10.0.0.{i}"}).status_code for i in range(12)]
    assert codes[-1] == 429


def test_account_cap_counts_failures_only(app_client, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "trust_proxy", True)    # behind nginx: one real IP per visitor
    client = TestClient(app_client, client=("127.0.0.1", 50000))
    login = lambda ip, pw: client.post("/web/auth/login", headers={"X-Real-IP": ip},  # noqa: E731
                                       json={"email": "officer@example.test", "password": pw}).status_code
    assert all(login("10.0.1.1", "test-pass-2") == 200 for _ in range(5))   # successes don't count
    assert {login(f"10.0.2.{i // 9}", "bad") for i in range(30)} == {401}    # 30 failures from 4 IPs
    assert login("10.0.3.1", "test-pass-2") == 429                           # now paused for everyone
    assert login("10.0.3.1", "bad") == 429


def test_proxy_header_ignored_unless_trusted(monkeypatch):
    from starlette.requests import Request

    from app.core.config import get_settings
    from app.core.security import client_key
    scope = {"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"x-real-ip", b"203.0.113.9")]}
    monkeypatch.setattr(get_settings(), "trust_proxy", False)
    assert client_key(Request(scope)) == "127.0.0.1"
    monkeypatch.setattr(get_settings(), "trust_proxy", True)
    assert client_key(Request(scope)) == "203.0.113.9"


def test_parallel_failures_cannot_pass_the_account_cap():
    from concurrent.futures import ThreadPoolExecutor

    from fastapi import HTTPException

    from app.core.security import RateLimiter
    lim = RateLimiter()

    def attempt(_):
        try:
            lim.check("victim@example.test", "login_failures", 30)
            return True
        except HTTPException:
            return False
    with ThreadPoolExecutor(16) as pool:
        assert sum(pool.map(attempt, range(100))) == 30


def test_same_account_signed_in_on_many_devices(app_client):
    devices = [signed_in(app_client, "analyst@example.test", "test-pass-1") for _ in range(3)]
    assert all(d.get("/web/auth/me").status_code == 200 for d in devices)
    devices[0].post("/web/auth/logout")                       # one person signing out…
    assert devices[0].get("/web/auth/me").status_code == 401
    assert all(d.get("/web/auth/me").status_code == 200 for d in devices[1:])   # …doesn't affect the others


def test_recall_in_a_user_chat_never_shows_admin_chats(app_client, monkeypatch):
    from app.chat import store, tools
    captured = {}
    monkeypatch.setattr(store, "search", lambda *a, **k: captured.update(k) or [])
    monkeypatch.setattr(tools, "get_embeddings", lambda: type("E", (), {"embed_query": lambda self, q: [1.0]})())
    chat = store.create_chat(owner="analyst@example.test")
    recall = tools.make_recall_tool(chat["id"], {"email": "officer@example.test", "role": "admin"})
    recall.invoke({"query": "Kestrel"})
    assert captured["owner"] == "analyst@example.test" and captured["is_admin"] is False


def test_recall_in_an_admin_chat_skips_other_accounts(app_client):
    from app.chat import store
    mine = store.create_chat(owner="officer@example.test")
    theirs = store.create_chat(owner="analyst@example.test")
    store.add_message(theirs["id"], "user", "planted text", embedding=[1.0, 0.0])
    store.add_message(mine["id"], "user", "my note", embedding=[1.0, 0.0])
    other = store.create_chat(owner="officer@example.test")
    hits = store.search([1.0, 0.0], exclude_chat=other["id"], owner="officer@example.test", is_admin=False)
    assert [h["chat_id"] for h in hits] == [mine["id"]]
