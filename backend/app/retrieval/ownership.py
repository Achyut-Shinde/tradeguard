"""Graph retrieval: walk up a supplier's live owners (Cypher) and package the facts for the rules engine."""
from __future__ import annotations

from app.core.neo4j import run_read
from app.rules.fifty_percent import Link
from app.rules.verdict import EntityFacts, SupplierFacts

RISK_TOPICS = {"debarment", "export.control", "export.control.linked", "export.risk", "forced.labor",
               "crime.terror", "role.pep", "gov.soe", "corp.disqual", "sanction.linked"}

# Every live OWNS link on a path of 1..depth steps above the supplier.
UP_CHAIN = """
MATCH (s:Entity {id: $id})
OPTIONAL MATCH p = (s)<-[:OWNS*1..%d]-(:Entity)
WHERE all(r IN relationships(p) WHERE r.status = 'live')
UNWIND CASE WHEN p IS NULL THEN [null] ELSE relationships(p) END AS r
WITH s, collect(DISTINCT r) AS rels
RETURN s { .id, .name, .is_sanctioned, .ofac_sdn, .topics, .conflict_owners_over_100 } AS supplier,
       [r IN rels WHERE r IS NOT NULL | {
           owner: startNode(r).id, asset: endNode(r).id, low: r.pct_low, high: r.pct_high,
           owner_name: startNode(r).name, owner_sanctioned: startNode(r).is_sanctioned,
           owner_sdn: startNode(r).ofac_sdn, asset_conflict: endNode(r).conflict_owners_over_100,
           pct_raw: r.pct_raw, start_date: r.start_date, sources: r.sources, record_ids: r.record_ids,
           flags: r.flags }] AS links
"""

ENDED = """
MATCH (s:Entity {id: $id})<-[r:OWNS {status: 'ended'}]-(o:Entity)
RETURN count(r) AS ended, sum(CASE WHEN o.is_sanctioned THEN 1 ELSE 0 END) AS ended_from_sanctioned
"""


def fetch_up_chain(entity_id: str, max_depth: int = 3) -> dict:
    rows = run_read(UP_CHAIN % max_depth, id=entity_id)
    if not rows:
        raise KeyError(f"Unknown entity: {entity_id}")
    return rows[0]


def supplier_facts(entity_id: str, max_depth: int = 3, match_confidence: float = 1.0,
                   trade_alerts: list[str] | None = None) -> tuple[SupplierFacts, list[dict]]:
    """Facts for `app.rules.verdict.evaluate`, plus the raw link rows (for evidence)."""
    chain = fetch_up_chain(entity_id, max_depth)
    s, links = chain["supplier"], chain["links"]
    ended = run_read(ENDED, id=entity_id)[0]
    entities = {l["owner"]: EntityFacts(l["owner"], l["owner_name"], l["owner_sanctioned"], l["owner_sdn"])
                for l in links}
    conflict = {l["asset"] for l in links if l["asset_conflict"]}
    if s["conflict_owners_over_100"]:
        conflict.add(s["id"])
    facts = SupplierFacts(
        supplier=EntityFacts(s["id"], s["name"], s["is_sanctioned"], s["ofac_sdn"]),
        entities=entities,
        live_links=[Link(l["owner"], l["asset"], l["low"], l["high"]) for l in links],
        conflict_assets=conflict,
        ended_links=ended["ended"],
        ended_links_from_sanctioned=ended["ended_from_sanctioned"],
        risk_topics=sorted(set(s["topics"]) & RISK_TOPICS),
        match_confidence=match_confidence,
        trade_alerts=trade_alerts or [],
    )
    return facts, links


def subgraph(entity_id: str, depth: int = 2, limit: int = 300) -> dict:
    """Bounded neighbourhood for the UI: owners above and companies below, plus listing flags.

    Returns {"nodes": [...], "edges": [...], "truncated": bool}; never more than `limit` nodes.
    """
    depth = max(1, min(depth, 3))
    rows = run_read(f"""
        MATCH (s:Entity {{id: $id}})
        OPTIONAL CALL (s) {{
            MATCH p = (s)-[:OWNS*1..{depth}]-(:Entity)
            WHERE all(r IN relationships(p) WHERE r.status = 'live')
            RETURN p LIMIT $limit
        }}
        WITH s, collect(p) AS paths
        WITH s, [x IN paths | nodes(x)] AS ns, [x IN paths | relationships(x)] AS rs
        WITH s, apoc.coll.toSet(apoc.coll.flatten(ns) + [s]) AS nodes, apoc.coll.toSet(apoc.coll.flatten(rs)) AS rels
        RETURN [n IN nodes[..$limit] | n {{ .id, .name, .schema, .countries, .is_sanctioned, .ofac_sdn,
                                            .us50_status, .us50_share_low }}] AS nodes,
               [r IN rels | {{ source: startNode(r).id, target: endNode(r).id, pct_low: r.pct_low,
                               pct_high: r.pct_high, flags: r.flags }}] AS edges,
               size(nodes) > $limit AS truncated
    """, id=entity_id, limit=limit)
    if not rows:
        raise KeyError(f"Unknown entity: {entity_id}")
    result = rows[0]
    kept = {n["id"] for n in result["nodes"]}
    result["edges"] = [e for e in result["edges"] if e["source"] in kept and e["target"] in kept]
    result["center"] = entity_id
    return result
