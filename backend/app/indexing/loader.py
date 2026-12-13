"""Phase 1 loading: write the cleaned tables into Neo4j in batches.

Writes are MERGE-based, so a rerun updates instead of duplicating. `reset_database` wipes
everything first when a clean rebuild is wanted.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable

import pandas as pd
from neo4j import Driver

from app.indexing.cleaning import CleanData

BATCH = 5000
Progress = Callable[[str], None]

SCHEMA_STATEMENTS = [
    "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (e:Entity) REQUIRE e.id IS UNIQUE",
    "CREATE CONSTRAINT listing_id IF NOT EXISTS FOR (l:Listing) REQUIRE l.id IS UNIQUE",
    "CREATE CONSTRAINT country_code IF NOT EXISTS FOR (c:Country) REQUIRE c.code IS UNIQUE",
    "CREATE CONSTRAINT authority_name IF NOT EXISTS FOR (a:Authority) REQUIRE a.name IS UNIQUE",
    "CREATE CONSTRAINT program_id IF NOT EXISTS FOR (p:Program) REQUIRE p.id IS UNIQUE",
    "CREATE INDEX entity_ofac_sdn IF NOT EXISTS FOR (e:Entity) ON (e.ofac_sdn)",
    "CREATE INDEX entity_sanctioned IF NOT EXISTS FOR (e:Entity) ON (e.is_sanctioned)",
    "CREATE INDEX owns_status IF NOT EXISTS FOR ()-[r:OWNS]-() ON (r.status)",
    "CREATE FULLTEXT INDEX entity_names IF NOT EXISTS FOR (e:Entity) ON EACH [e.name, e.names_text]",
]

# Labels allowed as a second label on Entity (from nodes.csv `schema`).
ENTITY_LABELS = {"Company", "Person", "Organization", "LegalEntity", "Vessel", "Airplane", "Asset", "PublicBody"}


def _clean_value(value):
    """Neo4j can't store NaN; pandas gives NaN for missing numbers."""
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _records(df: pd.DataFrame, columns: list[str]) -> list[dict]:
    return [{c: _clean_value(v) for c, v in zip(columns, row)} for row in df[columns].itertuples(index=False)]


def _batches(rows: list[dict], size: int = BATCH) -> Iterable[list[dict]]:
    for start in range(0, len(rows), size):
        yield rows[start:start + size]


def _write(driver: Driver, query: str, rows: list[dict], label: str, progress: Progress) -> None:
    for number, batch in enumerate(_batches(rows), start=1):
        driver.execute_query(query, rows=batch)
        if number % 10 == 0:
            progress(f"  {label}: {min(number * BATCH, len(rows)):,}/{len(rows):,}")
    progress(f"  {label}: {len(rows):,} done")


def reset_database(driver: Driver) -> None:
    with driver.session() as session:
        session.run("MATCH (n) CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 10000 ROWS").consume()


def create_schema(driver: Driver) -> None:
    for statement in SCHEMA_STATEMENTS:
        driver.execute_query(statement)


def load_entities(driver: Driver, data: CleanData, progress: Progress) -> None:
    columns = ["id", "schema", "name", "aliases", "names_text", "countries", "topics", "is_sanctioned",
               "target", "ofac_sdn", "datasets", "program_ids", "identifiers", "description",
               "source_url", "first_seen", "last_change", "kept_because"]
    for schema, group in data.entities.groupby("schema"):
        if schema not in ENTITY_LABELS:
            raise ValueError(f"Unexpected entity schema: {schema}")
        query = (f"UNWIND $rows AS r MERGE (e:Entity {{id: r.id}}) SET e:{schema} "
                 "SET e += r, e.conflict_owners_over_100 = false")
        _write(driver, query, _records(group, columns), f"Entity:{schema}", progress)

    conflict = [{"id": asset} for asset in sorted(data.conflict_assets)]
    _write(driver, "UNWIND $rows AS r MATCH (e:Entity {id: r.id}) SET e.conflict_owners_over_100 = true",
           conflict, "conflict flags", progress)

    countries = [{"id": eid, "code": code} for eid, codes in zip(data.entities["id"], data.entities["countries"])
                 for code in codes]
    _write(driver, "UNWIND $rows AS r MATCH (e:Entity {id: r.id}) "
                   "MERGE (c:Country {code: r.code}) MERGE (e)-[:IN_COUNTRY]->(c)",
           countries, "IN_COUNTRY", progress)


def load_ownership(driver: Driver, data: CleanData, progress: Progress) -> None:
    owns = data.owns.copy()
    owns["key"] = owns["owner_id"] + "|" + owns["asset_id"] + "|" + owns["status"]
    columns = ["key", "owner_id", "asset_id", "pct_low", "pct_high", "pct_raw", "start_date", "end_date",
               "role", "sources", "record_ids", "flags", "status"]
    query = ("UNWIND $rows AS r MATCH (o:Entity {id: r.owner_id}) MATCH (a:Entity {id: r.asset_id}) "
             "MERGE (o)-[x:OWNS {key: r.key}]->(a) "
             "SET x += r { .pct_low, .pct_high, .pct_raw, .start_date, .end_date, .role, .sources, "
             ".record_ids, .flags, .status }")
    _write(driver, query, _records(owns, columns), "OWNS", progress)

    related = data.related.copy()
    related["key"] = related["ownership_record_id"]
    query = ("UNWIND $rows AS r MATCH (a:Entity {id: r.owner_id}) MATCH (b:Entity {id: r.asset_id}) "
             "MERGE (a)-[x:RELATED_TO {key: r.key}]->(b) "
             "SET x.role = r.role, x.sources = r.source_datasets, x.status = r.status")
    _write(driver, query, _records(related, ["key", "owner_id", "asset_id", "role", "source_datasets", "status"]),
           "RELATED_TO", progress)


def load_listings(driver: Driver, data: CleanData, progress: Progress) -> None:
    columns = ["sanction_record_id", "entity_id", "authority", "authorities", "program", "program_id", "reason",
               "listing_date", "start_date", "end_date", "source_url", "kind", "regime"]
    query = """
        UNWIND $rows AS r
        MATCH (e:Entity {id: r.entity_id})
        MERGE (l:Listing {id: r.sanction_record_id})
        SET l.authority = r.authority, l.program = r.program, l.program_id = r.program_id,
            l.reason = r.reason, l.listing_date = r.listing_date, l.start_date = r.start_date,
            l.end_date = r.end_date, l.source_url = r.source_url, l.kind = r.kind, l.regime = r.regime
        MERGE (e)-[:LISTED_IN]->(l)
        FOREACH (name IN r.authorities |
            MERGE (a:Authority {name: name}) MERGE (l)-[:ISSUED_BY]->(a))
        FOREACH (_ IN CASE WHEN r.program_id <> '' THEN [1] ELSE [] END |
            MERGE (p:Program {id: r.program_id})
            SET p.name = CASE WHEN r.program <> '' THEN r.program ELSE p.name END
            MERGE (l)-[:UNDER_PROGRAM]->(p))
    """
    _write(driver, query, _records(data.listings, columns), "Listing", progress)


def load_all(driver: Driver, data: CleanData, progress: Progress = print) -> None:
    create_schema(driver)
    load_entities(driver, data, progress)
    load_ownership(driver, data, progress)
    load_listings(driver, data, progress)
    driver.execute_query("CALL db.awaitIndexes(300)")
