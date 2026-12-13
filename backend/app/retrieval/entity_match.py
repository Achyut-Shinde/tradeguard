"""Find the supplier's record: Neo4j fulltext search for candidates, rapidfuzz to score them.

Confidence (0–1) = best fuzzy score over the entity's name and aliases, nudged by country.
A typed name of 2+ words fully contained in a longer record name scores 0.9 (SUBSET_MATCH).
An official ID match (registration number, LEI, IMO...) is confidence 1.0.
"""
from __future__ import annotations

import re

from rapidfuzz import fuzz

from app.core.neo4j import run_read
from app.schemas.deal import MatchCandidate

# Legal-form words that say nothing about identity ("Alpha Components FZE" ≈ "Alpha Components LLC").
LEGAL_WORDS = {
    "ltd", "limited", "llc", "llp", "inc", "incorporated", "corp", "corporation", "co", "company", "plc", "gmbh",
    "ag", "sa", "sas", "srl", "spa", "bv", "nv", "ooo", "ao", "oao", "zao", "pao", "jsc", "pjsc", "ojsc", "fze",
    "fzco", "fzc", "pvt", "private", "pte", "group", "holding", "holdings", "the", "and", "of", "tov", "tob",
    # Russian / Ukrainian legal forms ("limited liability company", "joint-stock company", ...)
    "общество", "с", "ограниченной", "ответственностью", "акционерное", "публичное", "закрытое", "открытое",
    "ооо", "ао", "пао", "зао", "оао", "товариство", "з", "обмеженою", "відповідальністю", "тов",
}
TIE_MARGIN = 0.02   # candidates this close to the best are "the same name"
COUNTRY_ALIASES = {
    "uae": "ae", "united arab emirates": "ae", "india": "in", "russia": "ru", "russian federation": "ru",
    "china": "cn", "hong kong": "hk", "germany": "de", "uk": "gb", "united kingdom": "gb", "usa": "us",
    "united states": "us", "turkey": "tr", "turkiye": "tr", "singapore": "sg", "iran": "ir", "ukraine": "ua",
    "belarus": "by", "kazakhstan": "kz", "switzerland": "ch", "cyprus": "cy", "sweden": "se", "france": "fr",
}
CANDIDATE_POOL = 25
SUBSET_MATCH = 0.9   # every typed word (2+ words) appears in the record's name: strong, but below exact


def normalize(text: str) -> str:
    words = re.findall(r"\w+", text.casefold())
    kept = [w for w in words if w not in LEGAL_WORDS]
    return " ".join(kept or words)


def country_code(value: str) -> str:
    value = value.strip().casefold()
    return COUNTRY_ALIASES.get(value, value if len(value) == 2 else "")


def lucene_query(name: str) -> str:
    """'Alpha Components FZE' → 'alpha~1 components~1' (fuzzy terms, special characters removed)."""
    terms = [w for w in re.findall(r"\w+", name.casefold()) if w not in LEGAL_WORDS and len(w) > 1]
    terms = terms or re.findall(r"\w+", name.casefold())
    return " ".join(f"{t}~1" if len(t) > 3 else t for t in terms[:8])


def score(query: str, names: list[str], countries: list[str], wanted_country: str) -> tuple[float, str]:
    """Best fuzzy similarity over all names (0–1) with a small country adjustment."""
    q = normalize(query)
    best, best_name = 0.0, ""
    q_words = set(q.split())
    for name in names:
        n = normalize(name)
        s = fuzz.token_sort_ratio(q, n) / 100
        if len(q_words) >= 2 and q_words <= set(n.split()):
            s = max(s, SUBSET_MATCH)   # "Myanmar Yatai" inside "Myanmar Yatai International ..."
        if s > best:
            best, best_name = s, name
    if wanted_country and countries:
        best += 0.03 if wanted_country in countries else -0.10
    return max(0.0, min(1.0, best)), best_name


def by_identifier(identifier: str) -> list[MatchCandidate]:
    rows = run_read("""
        MATCH (e:Entity) WHERE any(i IN e.identifiers WHERE i = $v OR i ENDS WITH ':' + $v)
        RETURN e.id AS id, e.name AS name, e.schema AS schema, e.countries AS countries,
               e.is_sanctioned AS is_sanctioned LIMIT 5""", v=identifier.strip())
    return [MatchCandidate(**r, confidence=1.0, matched_on="identifier", matched_text=identifier) for r in rows]


def match_supplier(name: str, country: str = "", identifier: str = "", limit: int = 5) -> list[MatchCandidate]:
    """Ranked candidates for a typed supplier name (best first)."""
    if identifier:
        exact = by_identifier(identifier)
        if exact:
            return exact
    query = lucene_query(name)
    if not query:
        return []
    rows = run_read("""
        CALL db.index.fulltext.queryNodes('entity_names', $q) YIELD node, score
        RETURN node.id AS id, node.name AS name, node.schema AS schema, node.aliases AS aliases,
               node.countries AS countries, node.is_sanctioned AS is_sanctioned
        LIMIT $pool""", q=query, pool=CANDIDATE_POOL)
    wanted = country_code(country)
    candidates = []
    for r in rows:
        confidence, matched = score(name, [r["name"], *r["aliases"]], r["countries"], wanted)
        candidates.append(MatchCandidate(
            id=r["id"], name=r["name"], schema=r["schema"], countries=r["countries"],
            is_sanctioned=r["is_sanctioned"], confidence=round(confidence, 3),
            matched_on="name" if matched == r["name"] else "alias", matched_text=matched))
    candidates.sort(key=lambda c: c.confidence, reverse=True)
    return candidates[:limit]
