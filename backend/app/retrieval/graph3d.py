"""Small, display-only slices of the ownership graph for the 3D view.

Only headings leave the server: id (to focus), name, type, status group, size. No sources, identifiers or
descriptions. Every query is bounded so the browser never receives more than MAX_NODES nodes."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from app.core.config import get_settings
from app.core.neo4j import run_read

MAX_NODES = 2500
FOCUS_NODES = 150
SEEDS = 140            # biggest sanctioned owners
PER_SEED = 18          # assets kept per seed
PER_ASSET = 6          # next-level assets / co-owners kept per asset

_lock = threading.Lock()

NODE_FIELDS = """
  id: n.id, label: n.name, kind: coalesce(n.schema, 'Entity'),
  grp: CASE WHEN n.is_sanctioned THEN 'sanctioned'
            WHEN n.us50_status = 'BLOCKED' OR n.any50_status = 'BLOCKED' THEN 'blocked'
            WHEN n.us50_status = 'REVIEW' OR n.any50_status = 'REVIEW' THEN 'review'
            ELSE 'other' END
"""


def _label(name: str | None) -> str:
    name = " ".join((name or "Unnamed record").split())
    return name if len(name) <= 40 else name[:39].rstrip() + "…"


def share_text(low, high, raw) -> str:
    def fmt(x: float) -> str:
        return f"{x:g}%"
    if low is not None and high is not None:
        return fmt(low) if low == high else f"{fmt(low)}–{fmt(high)}"
    if low is not None:
        return fmt(low)
    return ""


def _links(ids: list[str]) -> list[dict]:
    rows = run_read("""
        MATCH (a:Entity)-[r:OWNS]->(b:Entity)
        WHERE a.id IN $ids AND b.id IN $ids AND r.status = 'live'
        RETURN a.id AS source, b.id AS target, r.pct_low AS low, r.pct_high AS high, r.pct_raw AS raw
        LIMIT 8000""", ids=ids)
    seen, links = set(), []
    for r in rows:
        key = (r["source"], r["target"])
        if key in seen or r["source"] == r["target"]:
            continue
        seen.add(key)
        links.append({"source": r["source"], "target": r["target"], "share": share_text(r["low"], r["high"], r["raw"])})
    return links


def _nodes(ids: list[str]) -> list[dict]:
    rows = run_read(f"MATCH (n:Entity) WHERE n.id IN $ids RETURN {{{NODE_FIELDS}}} AS n", ids=ids)
    return [{"id": r["n"]["id"], "label": _label(r["n"]["label"]), "kind": r["n"]["kind"],
             "group": r["n"]["grp"], "weight": 0} for r in rows]


def _assemble(ids: list[str]) -> dict:
    nodes = _nodes(ids)
    links = _links([n["id"] for n in nodes])
    degree: dict[str, int] = {}
    for link in links:
        degree[link["source"]] = degree.get(link["source"], 0) + 1
        degree[link["target"]] = degree.get(link["target"], 0) + 1
    for n in nodes:
        n["weight"] = degree.get(n["id"], 0)
    linked = {i for link in links for i in (link["source"], link["target"])}
    nodes = [n for n in nodes if n["id"] in linked]     # no floating dots
    return {"nodes": nodes, "links": links}


def build_overview() -> dict:
    """The network around the biggest sanctioned owners: their companies, those companies' companies and co-owners."""
    seeds = [r["id"] for r in run_read("""
        MATCH (s:Entity)-[r:OWNS]->(:Entity) WHERE s.is_sanctioned AND r.status = 'live'
        WITH s, count(r) AS d ORDER BY d DESC LIMIT $n RETURN s.id AS id""", n=SEEDS)]
    level1 = [r["id"] for r in run_read("""
        UNWIND $seeds AS sid MATCH (s:Entity {id: sid})-[r:OWNS]->(a:Entity) WHERE r.status = 'live'
        WITH sid, a ORDER BY a.is_sanctioned DESC, a.name
        WITH sid, collect(DISTINCT a.id)[..$k] AS ids UNWIND ids AS id RETURN DISTINCT id""", seeds=seeds, k=PER_SEED)]
    level2 = [r["id"] for r in run_read("""
        UNWIND $ids AS aid MATCH (a:Entity {id: aid})
        CALL (a) {
          MATCH (a)-[r:OWNS]->(b:Entity) WHERE r.status = 'live' RETURN b.id AS id LIMIT 4
          UNION
          MATCH (o:Entity)-[r:OWNS]->(a) WHERE r.status = 'live' RETURN o.id AS id LIMIT 3
        }
        RETURN DISTINCT id LIMIT $cap""", ids=level1, cap=MAX_NODES)]
    ids: list[str] = []
    for i in seeds + level1 + level2:
        if i not in ids:
            ids.append(i)
        if len(ids) >= MAX_NODES:
            break
    return _assemble(ids)


def overview() -> dict:
    """Cached in storage/graph_overview.json (the data only changes when the graph is rebuilt)."""
    path: Path = get_settings().storage_dir / "graph_overview.json"
    with _lock:
        if path.exists():
            return json.loads(path.read_text())
        data = build_overview()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        return data


def focus(node_id: str) -> dict:
    """One record and its owners / holdings up to 2 steps, capped."""
    rows = run_read("""
        MATCH (c:Entity {id: $id})
        OPTIONAL MATCH (c)-[r1:OWNS]-(n1:Entity) WHERE r1.status = 'live'
        WITH c, collect(DISTINCT n1)[..60] AS first
        UNWIND (CASE WHEN size(first) = 0 THEN [null] ELSE first END) AS n1
        OPTIONAL MATCH (n1)-[r2:OWNS]-(n2:Entity) WHERE r2.status = 'live'
        WITH c, first, collect(DISTINCT n2)[..$cap] AS second
        RETURN c.id AS center, [x IN first | x.id] AS first, [x IN second WHERE x IS NOT NULL | x.id] AS second
        """, id=node_id, cap=FOCUS_NODES)
    if not rows:
        raise KeyError(node_id)
    r = rows[0]
    ids = list(dict.fromkeys([r["center"], *r["first"], *r["second"]]))[:FOCUS_NODES]
    data = _assemble(ids)
    if not data["nodes"]:      # a record without live ownership links: show it alone
        data["nodes"] = _nodes([node_id])
    return data


def search(q: str, limit: int = 8) -> list[dict]:
    from app.retrieval.entity_match import match_supplier
    ids = [c.id for c in match_supplier(q, "", "", limit)]
    nodes = {n["id"]: n for n in _nodes(ids)} if ids else {}
    return [nodes[i] for i in ids if i in nodes]
