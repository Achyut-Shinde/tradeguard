"""One shared Neo4j driver for the whole backend."""
from functools import lru_cache

from neo4j import Driver, GraphDatabase

from app.core.config import get_settings


@lru_cache
def get_driver() -> Driver:
    settings = get_settings()
    if settings.neo4j_password is None:
        raise RuntimeError("NEO4J_PASSWORD is not set in backend/.env")
    return GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_username, settings.neo4j_password.get_secret_value()),
        notifications_min_severity="OFF",   # silence "property does not exist yet" style warnings
    )


def run_read(query: str, **params) -> list[dict]:
    """Run a read query and return plain dict records."""
    records, _, _ = get_driver().execute_query(
        query, params, database_=get_settings().neo4j_database, routing_="r"
    )
    return [record.data() for record in records]
