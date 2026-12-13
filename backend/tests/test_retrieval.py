"""Retrieval tests. Pure helpers always run; graph tests need the loaded Neo4j graph."""
from app.retrieval.entity_match import country_code, lucene_query, normalize, score
from app.retrieval.evidence import trade_alerts
from tests.conftest import needs_neo4j


def test_normalize_drops_legal_forms():
    assert normalize("Alpha Components FZE") == normalize("ALPHA COMPONENTS LLC") == "alpha components"
    assert normalize('ООО "Калипсо"') == "калипсо"


def test_lucene_query_is_fuzzy_and_safe():
    assert lucene_query('Alpha (Components) FZE!') == "alpha~1 components~1"


def test_score_prefers_country_match():
    same, _ = score("Beta Metals GmbH", ["BETA METALS GMBH"], ["de"], "de")
    other, _ = score("Beta Metals GmbH", ["BETA METALS GMBH"], ["ru"], "de")
    assert same > other and same >= 0.99


def test_country_aliases():
    assert country_code("UAE") == "ae" and country_code("in") == "in" and country_code("Atlantis") == ""


def test_trade_alert_prefix_match():
    assert trade_alerts("8542.31")[0].startswith("HS 8542.31")
    assert trade_alerts("7208") == []


@needs_neo4j
def test_screen_directly_listed_supplier_is_blocked():
    from app.core.neo4j import run_read
    from app.retrieval.screen import screen
    from app.schemas.deal import Deal

    row = run_read("MATCH (e:Entity:Company {ofac_sdn:true}) WHERE size(e.name) > 12 "
                   "RETURN e.name AS n, e.countries AS c LIMIT 1")[0]
    result = screen(Deal(supplier_name=row["n"], supplier_country=(row["c"] or [""])[0]))
    assert result.verdict.verdict == "BLOCKED" and result.listings


@needs_neo4j
def test_screen_blocked_through_ownership_shows_chain_and_sources():
    from app.core.neo4j import run_read
    from app.retrieval.screen import screen
    from app.schemas.deal import Deal

    row = run_read("MATCH (e:Entity:Company) WHERE e.us50_status='BLOCKED' AND e.us50_level=2 "
                   "AND NOT e.is_sanctioned RETURN e.id AS id, e.name AS n LIMIT 1")[0]
    result = screen(Deal(supplier_name=row["n"]), entity_id=row["id"])
    assert result.verdict.verdict == "BLOCKED"
    assert result.verdict.chain and result.link_evidence and all(e.record_ids for e in result.link_evidence)


@needs_neo4j
def test_subgraph_is_bounded():
    from app.core.neo4j import run_read
    from app.retrieval.ownership import subgraph

    hub = run_read("MATCH (o:Entity)-[r:OWNS {status:'live'}]->() WITH o, count(r) AS n "
                   "ORDER BY n DESC LIMIT 1 RETURN o.id AS id")[0]["id"]
    graph = subgraph(hub, depth=2, limit=50)
    assert len(graph["nodes"]) <= 50
