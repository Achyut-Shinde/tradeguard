"""Evidence for a verdict: who the entities are, their listings, and the source of each ownership link."""
from __future__ import annotations

import json
from functools import lru_cache

from app.core.config import get_settings
from app.core.neo4j import run_read
from app.schemas.deal import EntityBrief, LinkEvidence, ListingEvidence

MAX_LISTINGS_PER_ENTITY = 5


def entity_briefs(ids: list[str]) -> dict[str, EntityBrief]:
    rows = run_read("""
        MATCH (e:Entity) WHERE e.id IN $ids
        RETURN e.id AS id, e.name AS name, e.schema AS schema, e.countries AS countries,
               e.is_sanctioned AS is_sanctioned, e.ofac_sdn AS ofac_sdn, e.topics AS topics,
               e.source_url AS source_url""", ids=ids)
    return {r["id"]: EntityBrief(**r) for r in rows}


def listings_for(ids: list[str]) -> list[ListingEvidence]:
    """Up to 5 listings per entity, real sanctions first, newest first."""
    rows = run_read("""
        MATCH (e:Entity)-[:LISTED_IN]->(l:Listing) WHERE e.id IN $ids
        WITH e, l ORDER BY (l.kind = 'sanction') DESC, l.listing_date DESC
        WITH e, collect(l)[..$cap] AS ls
        UNWIND ls AS l
        RETURN l.id AS listing_id, e.id AS entity_id, l.authority AS authority, l.kind AS kind,
               l.regime AS regime, l.program AS program, l.reason AS reason,
               l.listing_date AS listing_date, l.source_url AS source_url""",
                    ids=ids, cap=MAX_LISTINGS_PER_ENTITY)
    return [ListingEvidence(**{k: (v or "") for k, v in r.items()}) for r in rows]


def link_evidence(links: list[dict], keep: set[tuple[str, str]] | None = None) -> list[LinkEvidence]:
    """Source records for the ownership links (only those in `keep`, if given)."""
    return [LinkEvidence(owner_id=l["owner"], asset_id=l["asset"], pct_raw=l["pct_raw"] or "",
                         start_date=l["start_date"] or "", sources=l["sources"] or [],
                         record_ids=l["record_ids"] or [], flags=l["flags"] or [])
            for l in links if keep is None or (l["owner"], l["asset"]) in keep]


@lru_cache
def _hs_codes() -> dict[str, str]:
    path = get_settings().config_dir / "high_risk_hs.json"
    return json.loads(path.read_text(encoding="utf-8"))["codes"]


def trade_alerts(hs_code: str) -> list[str]:
    """Optional product alert from the small high-risk HS list (prefix match)."""
    code = hs_code.strip().replace(" ", "")
    if not code:
        return []
    hits = [f"HS {code}: {label}" for prefix, label in _hs_codes().items()
            if code.startswith(prefix) or prefix.startswith(code)]
    return hits[:1]
