"""Phase 0 check: data files, Neo4j connection, OpenAI key.

Run from backend/:  uv run python -m scripts.check_setup
Add --llm to also make one tiny OpenAI call (costs a fraction of a cent).
"""
import json
import sys

from app.core.config import get_settings

# Expected data rows, from data/summary.json (header line excluded).
EXPECTED_ROWS = {
    "nodes.csv": "nodes_written",
    "ownership_active.csv": "ownership_active_written",
    "ownership_ended.csv": "ownership_ended_written",
    "sanctions.csv": "sanction_listings_written",
}


def count_rows(path) -> int:
    with path.open("rb") as handle:
        return sum(1 for _ in handle) - 1


def check_data() -> bool:
    data_dir = get_settings().data_dir
    summary = json.loads((data_dir / "summary.json").read_text())
    ok = True
    for filename, key in EXPECTED_ROWS.items():
        path = data_dir / filename
        if not path.exists():
            print(f"  FAIL  {filename}: missing")
            ok = False
            continue
        rows, expected = count_rows(path), summary[key]
        status = "ok  " if rows == expected else "FAIL"
        ok &= rows == expected
        print(f"  {status}  {filename}: {rows:,} rows (expected {expected:,})")
    return ok


def check_neo4j() -> bool:
    from app.core.neo4j import get_driver, run_read

    try:
        get_driver().verify_connectivity()
        version = run_read("CALL dbms.components() YIELD name, versions, edition "
                           "RETURN name, versions[0] AS version, edition")[0]
        print(f"  ok    {version['name']} {version['version']} ({version['edition']})")
    except Exception as exc:  # noqa: BLE001 - report any connection problem plainly
        print(f"  FAIL  Neo4j: {type(exc).__name__}: {exc}")
        return False
    try:
        apoc = run_read("RETURN apoc.version() AS v")[0]["v"]
        print(f"  ok    APOC {apoc}")
    except Exception:  # noqa: BLE001
        print("  WARN  APOC not available (langchain-neo4j schema reading needs it)")
    return True


def check_openai(call_model: bool) -> bool:
    from app.core.llm import provider

    name = provider()
    if name is None:
        print("  WARN  no AI key set (AZURE_OPENAI_ENDPOINT + AZURE_OPENAI_API_KEY, or OPENAI_API_KEY)")
        return True
    print(f"  ok    provider: {name}")
    if call_model:
        from app.core.llm import get_chat_model, get_embeddings

        reply = get_chat_model().invoke("Reply with the single word: ready")
        print(f"  ok    chat model replied: {reply.content!r}")
        vector = get_embeddings().embed_query("ready")
        print(f"  ok    embedding model returned {len(vector)} numbers")
    return True


def main() -> int:
    print("Data files")
    data_ok = check_data()
    print("Neo4j")
    neo4j_ok = check_neo4j()
    print("AI models")
    check_openai("--llm" in sys.argv)
    passed = data_ok and neo4j_ok
    print("\nPhase 0 check:", "PASSED" if passed else "FAILED")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
