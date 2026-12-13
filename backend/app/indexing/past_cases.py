"""Past-case memory: memos → lessons (silver) → officer approval (gold) → used in new screenings.

Extraction uses the LLM (LangChain structured output). Without an OpenAI key, a fallback reads the
memo's own "Lesson" and "Signals" lines, so the demo still has a memory; `extracted_by` records which.
"""
from __future__ import annotations

import re
import textwrap
from pathlib import Path

from neo4j import Driver

from app.core.llm import load_prompt
from app.core.neo4j import run_read
from app.schemas.memory import ExtractedPattern, ExtractedPatternSet, RiskPattern



def _normal(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def load_memos(folder: Path) -> list[dict]:
    memos = []
    for path in sorted(folder.glob("CASE-*.md")):
        text = path.read_text(encoding="utf-8")
        decision = re.search(r"Decision:\s*\*\*(\w+)\*\*", text)
        date = re.search(r"Date:\s*([\d-]+)", text)
        title = text.splitlines()[0].lstrip("# ").strip()
        memos.append({"case_id": path.stem, "title": title, "text": text, "file": path.name,
                      "decision": decision.group(1) if decision else "", "date": date.group(1) if date else ""})
    return memos


def extract_with_llm(memo: dict, llm) -> list[ExtractedPattern]:
    result: ExtractedPatternSet = llm.with_structured_output(ExtractedPatternSet).invoke(
        [("system", load_prompt("pattern_extraction")), ("user", "UNTRUSTED MEMO TEXT:\n" + memo["text"])])
    return result.patterns


def extract_from_lesson_section(memo: dict) -> list[ExtractedPattern]:
    """Fallback without an LLM: the memo's own Lesson + Signals lines."""
    lesson = re.search(r"## Lesson\s*\n(.+?)\nSignals:\s*(.+)", memo["text"], re.S)
    if not lesson:
        return []
    sentence, signals = lesson.group(1).strip(), [s.strip() for s in lesson.group(2).split(",")]
    action = {"BLOCKED": "block", "CLEARED": "clear"}.get(memo["decision"], "escalate")
    title = textwrap.shorten(re.split(r"[,;]", sentence)[0], 70, placeholder="…").rstrip(". ")
    return [ExtractedPattern(title=title, lesson=sentence, signals=signals,
                             recommended_action=action, evidence_quote=sentence)]


def verified(memo: dict, patterns: list[ExtractedPattern]) -> tuple[list[ExtractedPattern], int]:
    """Keep only patterns whose quote really appears in the memo (guards against invented evidence)."""
    text = _normal(memo["text"])
    kept = [p for p in patterns if p.evidence_quote.strip() and _normal(p.evidence_quote) in text]
    return kept, len(patterns) - len(kept)


def store(driver: Driver, memo: dict, patterns: list[ExtractedPattern], extracted_by: str) -> list[RiskPattern]:
    """MERGE PastCase + RiskPattern nodes. A gold lesson stays gold only if its text is unchanged;
    lessons from an earlier run that no longer exist are removed."""
    stored = [RiskPattern(**p.model_dump(), id=f"{memo['case_id']}-P{i}", case_id=memo["case_id"],
                          extracted_by=extracted_by) for i, p in enumerate(patterns, start=1)]
    driver.execute_query("""
        MERGE (c:PastCase {id: $case.case_id})
        SET c.title = $case.title, c.decision = $case.decision, c.date = $case.date, c.file = $case.file,
            c.synthetic = true, c.text = $case.text
        WITH c
        UNWIND $patterns AS p
        MERGE (r:RiskPattern {id: p.id})
        SET r.status = CASE WHEN r.status = 'gold' AND r.lesson = p.lesson THEN 'gold' ELSE 'silver' END,
            r.embedding = CASE WHEN r.lesson = p.lesson THEN r.embedding ELSE null END
        SET r.title = p.title, r.lesson = p.lesson, r.signals = p.signals,
            r.recommended_action = p.recommended_action, r.evidence_quote = p.evidence_quote,
            r.case_id = p.case_id, r.extracted_by = p.extracted_by
        MERGE (c)-[:SHOWS]->(r)
    """, case=memo, patterns=[p.model_dump() for p in stored])
    driver.execute_query("MATCH (r:RiskPattern {case_id: $case}) WHERE NOT r.id IN $ids DETACH DELETE r",
                         case=memo["case_id"], ids=[p.id for p in stored])
    return stored


def list_patterns(status: str | None = None) -> list[dict]:
    rows = run_read("""
        MATCH (r:RiskPattern) WHERE $status IS NULL OR r.status = $status
        RETURN r { .id, .title, .lesson, .signals, .recommended_action, .evidence_quote, .case_id, .status,
                   .extracted_by, .approved_by, .approved_at } AS p ORDER BY r.id""", status=status)
    return [r["p"] for r in rows]


def approve(driver: Driver, pattern_ids: list[str], approver: str) -> int:
    records, _, _ = driver.execute_query("""
        MATCH (r:RiskPattern) WHERE r.id IN $ids
        SET r.status = 'gold', r.approved_by = $who, r.approved_at = toString(datetime())
        RETURN count(r) AS n""", ids=pattern_ids, who=approver)
    return records[0]["n"]


def find_patterns(signals: list[str], include_silver: bool = False, limit: int = 3) -> list[dict]:
    """Approved lessons that share signals with this deal, most overlap first."""
    rows = run_read("""
        MATCH (r:RiskPattern) WHERE (r.status = 'gold' OR $silver)
        WITH r, size([s IN r.signals WHERE s IN $signals]) AS overlap WHERE overlap > 0
        RETURN r { .id, .title, .lesson, .signals, .recommended_action, .evidence_quote, .case_id, .status }
               AS p, overlap
        ORDER BY overlap DESC, r.id LIMIT $limit""", signals=signals, silver=include_silver, limit=limit)
    return [r["p"] for r in rows]


VECTOR_INDEX = "risk_pattern_embedding"


def embed_gold_patterns(driver: Driver, embeddings) -> int:
    """Store an embedding on each approved lesson and keep a Neo4j vector index (needs OpenAI)."""
    rows = run_read("MATCH (r:RiskPattern {status:'gold'}) WHERE r.embedding IS NULL "
                    "RETURN r.id AS id, r.title + '. ' + r.lesson AS text")
    if not rows:
        return 0
    vectors = embeddings.embed_documents([r["text"] for r in rows])
    driver.execute_query("UNWIND $rows AS r MATCH (p:RiskPattern {id: r.id}) "
                         "CALL db.create.setNodeVectorProperty(p, 'embedding', r.v)",
                         rows=[{"id": r["id"], "v": v} for r, v in zip(rows, vectors)])
    driver.execute_query(f"CREATE VECTOR INDEX {VECTOR_INDEX} IF NOT EXISTS FOR (r:RiskPattern) ON (r.embedding) "
                         "OPTIONS {indexConfig: {`vector.dimensions`: $dims, `vector.similarity_function`: 'cosine'}}",
                         dims=len(vectors[0]))
    return len(rows)


def similar_patterns(text: str, embeddings, limit: int = 3) -> list[dict]:
    """Semantic search over approved lessons (only when embeddings exist)."""
    rows = run_read(f"CALL db.index.vector.queryNodes('{VECTOR_INDEX}', $k, $v) YIELD node, score "
                    "WHERE node.status = 'gold' RETURN node { .id, .title, .lesson, .signals, .recommended_action, "
                    ".evidence_quote, .case_id, .status } AS p, score",
                    k=limit, v=embeddings.embed_query(text))
    return [dict(r["p"], similarity=round(r["score"], 3)) for r in rows]
