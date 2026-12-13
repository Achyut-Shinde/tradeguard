"""Pre-compute the 50% rule over the whole graph once and store the result on each Entity.

Properties written (null when untouched):
  us50_status / us50_level / us50_share_low / us50_share_high   seeds = OFAC SDN entities
  any50_status / any50_level / ...                              seeds = any sanctioned entity
Statuses: LISTED, BLOCKED, REVIEW, LINKED (see app/rules/fifty_percent.py).
"""
from __future__ import annotations

from collections import Counter

from neo4j import Driver

from app.core.config import get_settings
from app.rules.fifty_percent import BLOCKED, Link, Status, propagate

BATCH = 10000


def _read(driver: Driver, query: str) -> list:
    records, _, _ = driver.execute_query(query, database_=get_settings().neo4j_database)
    return records


def _write_statuses(driver: Driver, prefix: str, statuses: dict[str, Status]) -> None:
    driver.execute_query(f"MATCH (e:Entity) WHERE e.{prefix}_status IS NOT NULL "
                         f"SET e.{prefix}_status = null, e.{prefix}_level = null, "
                         f"e.{prefix}_share_low = null, e.{prefix}_share_high = null")
    rows = [{"id": eid, "status": s.status, "level": s.level, "low": s.share_low, "high": s.share_high}
            for eid, s in statuses.items()]
    query = (f"UNWIND $rows AS r MATCH (e:Entity {{id: r.id}}) SET e.{prefix}_status = r.status, "
             f"e.{prefix}_level = r.level, e.{prefix}_share_low = r.low, e.{prefix}_share_high = r.high")
    for start in range(0, len(rows), BATCH):
        driver.execute_query(query, rows=rows[start:start + BATCH])


def compute_and_write_flags(driver: Driver, max_depth: int = 3) -> dict:
    links = [Link(r["o"], r["a"], r["low"], r["high"]) for r in _read(driver,
             "MATCH (o:Entity)-[r:OWNS {status:'live'}]->(a:Entity) "
             "RETURN o.id AS o, a.id AS a, r.pct_low AS low, r.pct_high AS high")]
    ofac_seeds = [r["id"] for r in _read(driver, "MATCH (e:Entity {ofac_sdn:true}) RETURN e.id AS id")]
    any_seeds = [r["id"] for r in _read(driver, "MATCH (e:Entity {is_sanctioned:true}) RETURN e.id AS id")]
    conflict = {r["id"] for r in _read(driver,
                "MATCH (e:Entity {conflict_owners_over_100:true}) RETURN e.id AS id")}
    sanctioned = set(any_seeds)

    summary = {"live_links_used": len(links), "max_depth": max_depth}
    for prefix, seeds in (("us50", ofac_seeds), ("any50", any_seeds)):
        statuses = propagate(links, seeds, max_depth, conflict)
        _write_statuses(driver, prefix, statuses)
        hidden = {eid: s for eid, s in statuses.items() if eid not in sanctioned}
        summary[prefix] = {
            "seeds": len(seeds),
            "by_status": dict(Counter(s.status for s in statuses.values())),
            # The headline: blocked only through ownership, on no list themselves.
            "unlisted_by_status": dict(Counter(s.status for s in hidden.values())),
            "unlisted_blocked_by_level": dict(sorted(Counter(
                s.level for s in hidden.values() if s.status == BLOCKED).items())),
        }

    # How our US 50% result compares with OpenSanctions' own `sanction.control` tag (no % threshold there).
    tagged = {r["id"] for r in _read(driver,
              "MATCH (e:Entity) WHERE 'sanction.control' IN e.topics AND NOT e.is_sanctioned RETURN e.id AS id")}
    flagged = {r["id"]: r["s"] for r in _read(driver,
               "MATCH (e:Entity) WHERE e.us50_status IN ['BLOCKED','REVIEW','LINKED'] AND NOT e.is_sanctioned "
               "RETURN e.id AS id, e.us50_status AS s")}
    summary["vs_sanction_control_tag"] = {
        "tagged_unlisted": len(tagged),
        "tagged_and_flagged_by_us50": dict(Counter(flagged[i] for i in tagged if i in flagged)),
        "tagged_not_flagged_by_us50": len(tagged - set(flagged)),
    }
    return summary
