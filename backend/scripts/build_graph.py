"""Build the knowledge graph: clean CSVs → load Neo4j → pre-compute 50% rule flags.

Run from backend/:
    uv run python -m scripts.build_graph --reset     # full rebuild (wipes Neo4j first)
    uv run python -m scripts.build_graph --flags-only  # recompute 50% flags on the loaded graph
Writes a summary to storage/build_report.json.
"""
import argparse
import json
import time

from app.core.config import get_settings
from app.core.neo4j import get_driver, run_read

COUNT_QUERIES = {
    "entities": "MATCH (e:Entity) RETURN count(e) AS n",
    "owns_live": "MATCH ()-[r:OWNS {status:'live'}]->() RETURN count(r) AS n",
    "owns_ended": "MATCH ()-[r:OWNS {status:'ended'}]->() RETURN count(r) AS n",
    "related_to": "MATCH ()-[r:RELATED_TO]->() RETURN count(r) AS n",
    "listings": "MATCH (l:Listing) RETURN count(l) AS n",
    "authorities": "MATCH (a:Authority) RETURN count(a) AS n",
    "programs": "MATCH (p:Program) RETURN count(p) AS n",
    "countries": "MATCH (c:Country) RETURN count(c) AS n",
    "sanctioned_entities": "MATCH (e:Entity {is_sanctioned:true}) RETURN count(e) AS n",
    "ofac_sdn_entities": "MATCH (e:Entity {ofac_sdn:true}) RETURN count(e) AS n",
}

# Headline check: unlisted companies directly ≥50% owned by an OFAC SDN party (expected 2,179 / 2,205 links).
HEADLINE_QUERY = """
MATCH (o:Entity {ofac_sdn:true})-[r:OWNS {status:'live'}]->(a:Entity {is_sanctioned:false})
WHERE r.pct_low >= 50
RETURN count(r) AS links, count(DISTINCT a) AS companies
"""


def graph_counts() -> dict:
    return {name: run_read(query)[0]["n"] for name, query in COUNT_QUERIES.items()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="wipe Neo4j before loading")
    parser.add_argument("--flags-only", action="store_true", help="only recompute 50%% rule flags")
    parser.add_argument("--no-flags", action="store_true", help="load facts but skip the 50%% rule pass")
    args = parser.parse_args()

    settings = get_settings()
    driver = get_driver()
    report_path = settings.storage_dir / "build_report.json"
    report = json.loads(report_path.read_text()) if report_path.exists() else {}
    started = time.monotonic()

    if not args.flags_only:
        from app.indexing.cleaning import clean_all
        from app.indexing.loader import load_all, reset_database

        print("Cleaning CSVs...")
        data = clean_all(settings.data_dir, settings.config_dir, settings.data_snapshot_date)
        report["cleaning"] = data.stats.counts
        if args.reset:
            print("Resetting Neo4j...")
            reset_database(driver)
        print("Loading Neo4j...")
        load_all(driver, data)
        report["graph"] = graph_counts()
        report["headline_direct_ofac_50"] = run_read(HEADLINE_QUERY)[0]
        report["snapshot_date"] = settings.data_snapshot_date

    if not args.no_flags:
        from app.indexing.blocked_flags import compute_and_write_flags

        print("Applying the 50% rule to the whole graph...")
        report["rules"] = compute_and_write_flags(driver, settings.ownership_max_depth)

    report["build_seconds"] = round(time.monotonic() - started, 1)
    report_path.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
