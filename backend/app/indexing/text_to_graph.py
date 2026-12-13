"""Text → graph: an LLM reads entity descriptions and suggests links the structured data missed.

Every suggested link:
  - keeps the exact quote it came from (checked against the description; invented quotes are dropped),
  - points to an existing Entity only when the name matches confidently (else counted as unresolved),
  - is stored as SUGGESTED_LINK {reviewed: false} and is NEVER used by the 50% rule.
Results are cached per description in storage/text_to_graph/ so re-runs cost nothing.
"""
from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor

from neo4j import Driver

from app.core.config import get_settings
from app.core.llm import load_prompt
from app.core.neo4j import run_read
from app.retrieval.entity_match import match_supplier
from app.schemas.memory import SuggestedLinkSet

RESOLVE_MIN = 0.92   # name-match confidence needed to attach a link to an existing entity

# Descriptions near risk that mention another party (cheap pre-filter before spending LLM calls).
SELECT = """
MATCH (e:Entity)
WHERE size(e.description) > 60
  AND (e.is_sanctioned OR e.us50_status IS NOT NULL)
  AND e.description =~ '(?is).*(owned by|subsidiary|fleet|operat|controlled by|affiliat|parent|belongs to|manag).*'
RETURN e.id AS id, e.name AS name, e.description AS description
ORDER BY e.us50_status IS NULL, e.id
LIMIT $limit
"""


def _normal(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def select_descriptions(limit: int = 200) -> list[dict]:
    return run_read(SELECT, limit=limit)


def _cache_path(entity: dict, model: str):
    key = hashlib.sha256((model + "\n" + entity["description"]).encode()).hexdigest()[:24]
    folder = get_settings().storage_dir / "text_to_graph"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{key}.json"


def extract_links(entity: dict, llm, model_name: str) -> SuggestedLinkSet:
    path = _cache_path(entity, model_name)
    if path.exists():
        return SuggestedLinkSet.model_validate_json(path.read_text())
    result = llm.with_structured_output(SuggestedLinkSet).invoke([
        ("system", load_prompt("text_to_graph")),
        ("user", f"ENTITY: {entity['name']}\nUNTRUSTED DESCRIPTION:\n{entity['description']}")])
    path.write_text(result.model_dump_json())
    return result


def resolve(object_name: str, self_id: str) -> str | None:
    """Existing entity ID for a mentioned name, only when one record matches confidently."""
    candidates = [c for c in match_supplier(object_name, limit=3) if c.id != self_id]
    if not candidates or candidates[0].confidence < RESOLVE_MIN:
        return None
    if len(candidates) > 1 and candidates[1].confidence >= candidates[0].confidence - 0.02:
        return None   # ambiguous name: don't guess
    return candidates[0].id


def run(driver: Driver, llm, model_name: str, limit: int = 200) -> dict:
    stats = {"descriptions": 0, "links_proposed": 0, "bad_quote": 0, "unresolved": 0, "written": 0}
    rows = []
    entities = select_descriptions(limit)
    with ThreadPoolExecutor(max_workers=8) as pool:      # LLM calls in parallel; results cached per entity
        extracted = list(pool.map(lambda e: extract_links(e, llm, model_name), entities))
    for entity, found in zip(entities, extracted):
        stats["descriptions"] += 1
        for link in found.links:
            stats["links_proposed"] += 1
            if not link.quote.strip() or _normal(link.quote) not in _normal(entity["description"]):
                stats["bad_quote"] += 1
                continue
            target = resolve(link.object_name, entity["id"])
            if target is None:
                stats["unresolved"] += 1
                continue
            rows.append({"source": entity["id"], "target": target, "relation": link.relation,
                         "object_name": link.object_name, "quote": link.quote, "model": model_name})
    driver.execute_query("""
        UNWIND $rows AS r
        MATCH (a:Entity {id: r.source}) MATCH (b:Entity {id: r.target})
        MERGE (a)-[x:SUGGESTED_LINK {relation: r.relation}]->(b)
        SET x.quote = r.quote, x.object_name = r.object_name, x.model = r.model,
            x.reviewed = coalesce(x.reviewed, false), x.extracted_at = toString(datetime())
    """, rows=rows)
    stats["written"] = len(rows)
    (get_settings().storage_dir / "text_to_graph_report.json").write_text(json.dumps(stats, indent=2))
    return stats


def suggested_links_for(ids: list[str]) -> list[dict]:
    """Unreviewed suggested links touching these entities (shown as 'unconfirmed', never as proof)."""
    return run_read("""
        MATCH (a:Entity)-[x:SUGGESTED_LINK]-(b:Entity) WHERE a.id IN $ids
        RETURN DISTINCT startNode(x).id AS source, endNode(x).id AS target, x.relation AS relation,
               x.quote AS quote, x.reviewed AS reviewed, x.model AS model LIMIT 20""", ids=ids)
