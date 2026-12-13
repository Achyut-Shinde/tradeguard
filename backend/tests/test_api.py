"""API smoke tests against the real graph (no LLM: template findings)."""
import uuid

import pytest
from fastapi.testclient import TestClient

from tests.conftest import needs_neo4j

pytestmark = needs_neo4j


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from langgraph.checkpoint.memory import InMemorySaver

    from app.core.config import get_settings
    from app.workflows import checkpoint, screening_graph

    saver = InMemorySaver()
    monkeypatch.setattr(get_settings(), "storage_dir", tmp_path)
    monkeypatch.setattr(screening_graph, "llm_available", lambda: False)
    monkeypatch.setattr(screening_graph, "get_checkpointer", lambda: saver)
    from app.core.auth import require_admin
    from app.main import app
    app.dependency_overrides[require_admin] = lambda: {"email": "admin@example.test", "role": "admin"}
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health(client):
    body = client.get("/health").json()
    assert body["neo4j"] == "ok" and body["entities"] > 200_000


def test_screen_decide_and_download(client):
    from app.core.neo4j import run_read

    row = run_read("MATCH (e:Entity:Company) WHERE e.us50_status='BLOCKED' AND NOT e.is_sanctioned "
                   "RETURN e.id AS id, e.name AS n LIMIT 1")[0]
    deal_id = "T-" + uuid.uuid4().hex[:6]
    started = client.post("/screen", json={"deal": {"deal_id": deal_id, "supplier_name": row["n"]},
                                           "entity_id": row["id"]}).json()
    assert started["status"] == "awaiting_officer" and started["verdict"]["verdict"] == "BLOCKED"
    assert client.post(f"/screen/{deal_id}/decision", json={"action": "override", "final_verdict": "CLEAR"}
                       ).status_code == 422
    done = client.post(f"/screen/{deal_id}/decision", json={"action": "approve", "officer": "t"}).json()
    assert done["status"] == "done" and done["final_verdict"] == "BLOCKED"
    assert client.get(f"/reports/{deal_id}.pdf").status_code == 200


def test_batch_and_subgraph_cap(client):
    body = client.post("/screen/batch", json={"deals": [{"supplier_name": "Aberdeen Group"},
                                                        {"supplier_name": "Myanmar Yatai"}]}).json()
    assert sum(body["counts"].values()) == 2
    blocked = body["results"][1]
    graph = client.get("/graph/subgraph", params={"id": blocked["matched_id"], "depth": 3, "limit": 50}).json()
    assert len(graph["nodes"]) <= 50


def test_ask_without_key_is_503(client, monkeypatch):
    from app.api import explore
    monkeypatch.setattr(explore, "llm_available", lambda: False)
    assert client.post("/ask", json={"question": "who owns x?"}).status_code == 503
