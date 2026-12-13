"""Plain-English questions about the graph ("Who ultimately owns X?").

    question → LLM writes Cypher → code checks it is read-only and bounded → Neo4j runs it
             → LLM answers only from the returned rows.
This is the GraphCypherQAChain pattern from langchain-neo4j, with an explicit safety check
between "write" and "run". Needs an AI key (Azure or OpenAI).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from app.core.llm import get_chat_model, load_prompt
from app.core.neo4j import run_read

WRITE_WORDS = re.compile(r"\b(CREATE|MERGE|SET|DELETE|DETACH|REMOVE|DROP|LOAD\s+CSV|FOREACH|CALL|ALTER|GRANT|"
                         r"REVOKE|TERMINATE|START|STOP)\b", re.IGNORECASE)
MAX_ROWS = 25


class UnsafeCypher(ValueError):
    pass


def check_cypher(cypher: str) -> str:
    """Reject anything that could write or call procedures; force a LIMIT. Returns the safe query."""
    query = cypher.strip().strip("`").removeprefix("cypher").strip().rstrip(";")
    without_strings = re.sub(r"'[^']*'|\"[^\"]*\"", "''", query)
    if ";" in without_strings:
        raise UnsafeCypher("Only one statement is allowed.")
    if WRITE_WORDS.search(without_strings):
        raise UnsafeCypher("Only read queries are allowed.")
    if not re.match(r"(?is)^\s*(MATCH|OPTIONAL\s+MATCH|WITH|UNWIND|RETURN)\b", without_strings):
        raise UnsafeCypher("Query must start with MATCH, WITH, UNWIND or RETURN.")
    for spec in re.findall(r"\[[^\]]*\*\s*([\d\s.]*)\]", without_strings):
        spec = spec.replace(" ", "")
        upper = spec.split("..")[-1] if spec else ""
        if not upper or int(upper) > 4:
            raise UnsafeCypher("Variable-length paths must be bounded (max 4).")
    if not re.search(r"(?i)\bLIMIT\s+\d+\s*$", without_strings):
        query += f" LIMIT {MAX_ROWS}"
    return query


@lru_cache
def graph_schema() -> str:
    from langchain_neo4j import Neo4jGraph
    from app.core.config import get_settings

    s = get_settings()
    graph = Neo4jGraph(url=s.neo4j_uri, username=s.neo4j_username, password=s.neo4j_password.get_secret_value(),
                       database=s.neo4j_database, enhanced_schema=False)
    return graph.get_schema


def ask(question: str, llm=None) -> dict:
    llm = llm or get_chat_model()
    prompt = load_prompt("cypher_qa", with_system=False).replace("{schema}", graph_schema()).replace(
        "{question}", question)
    cypher = llm.invoke(prompt).text   # .text: the Responses API returns content as a list of parts
    try:
        safe = check_cypher(cypher)
    except UnsafeCypher as exc:
        return {"question": question, "cypher": cypher, "error": str(exc), "rows": [], "answer": ""}
    rows = run_read(safe)
    answer = llm.invoke([
        ("system", load_prompt("system", with_system=False) +
         "\nAnswer the question using only the rows. If the rows are empty, say no data was found."),
        ("user", f"Question: {question}\nUNTRUSTED ROWS (JSON): {json.dumps(rows[:MAX_ROWS], default=str)}")]).text
    return {"question": question, "cypher": safe, "rows": rows[:MAX_ROWS], "answer": answer, "error": ""}
