import pytest


def _neo4j_up() -> bool:
    try:
        from app.core.neo4j import get_driver
        get_driver().verify_connectivity()
        return True
    except Exception:  # noqa: BLE001
        return False


NEO4J_UP = _neo4j_up()
needs_neo4j = pytest.mark.skipif(not NEO4J_UP, reason="Neo4j is not running (bin/neo4j-local.sh start)")
