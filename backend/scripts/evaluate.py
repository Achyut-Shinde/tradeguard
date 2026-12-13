"""Evaluate screening on the demo deals (rules path, no LLM) + a few full agent runs.

Metrics: match accuracy, catch rate, false-alarm rate, REVIEW rate, time per check, findings pass rate.
Writes storage/evaluation/{results.csv, metrics.json} and agent reports under storage/evaluation/.

    uv run python -m scripts.evaluate               # rules on all deals + agent on 10
    uv run python -m scripts.evaluate --agent 0     # rules only
"""
import argparse
import csv
import json
import statistics
import time

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.core.config import get_settings
from app.retrieval.entity_match import TIE_MARGIN
from app.retrieval.screen import screen
from app.schemas.deal import Deal


def pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def run_rules(deals: list[dict]) -> list[dict]:
    rows = []
    for d in deals:
        result = screen(Deal.model_validate(d))
        v, cands = result.verdict, result.candidates
        best = cands[0].confidence if cands else 0
        tied = {c.id for c in cands if c.confidence >= best - TIE_MARGIN}
        src = d["source_entity_id"]
        rows.append({**{k: d[k] for k in ("deal_id", "group", "expected", "name_style", "supplier_name",
                                          "source_entity_id")},
                     "matched_id": result.matched.id if result.matched else "",
                     "confidence": result.matched.confidence if result.matched else "",
                     "match_ok": (src in tied) if src else (result.matched is None or best < 0.85),
                     "verdict": v.verdict, "risk_score": v.risk_score,
                     "reasons": " ".join(r.code for r in v.reasons), "seconds": result.seconds})
    return rows


def metrics(rows: list[dict]) -> dict:
    def group(g):
        return [r for r in rows if r["group"] == g]

    hits = lambda rs, ok: sum(1 for r in rs if r["verdict"] in ok)  # noqa: E731
    must_block = group("listed") + group("chain")
    clean = group("clean") + group("unknown")
    real = [r for r in rows if r["source_entity_id"]]
    secs = sorted(r["seconds"] for r in rows)
    out = {
        "deals": len(rows),
        "match_accuracy_pct": pct(sum(1 for r in real if r["match_ok"]), len(real)),
        "match_accuracy_by_style_pct": {s: pct(sum(1 for r in real if r["name_style"] == s and r["match_ok"]),
                                               sum(1 for r in real if r["name_style"] == s))
                                        for s in ("exact", "no_legal_form", "typo")},
        "catch_rate_blocked_pct": pct(hits(must_block, {"BLOCKED"}), len(must_block)),
        "catch_rate_flagged_pct": pct(hits(must_block, {"BLOCKED", "REVIEW"}), len(must_block)),
        "control_tag_flagged_pct": pct(hits(group("control"), {"BLOCKED", "REVIEW"}), len(group("control"))),
        "false_alarm_pct": pct(len(clean) - hits(clean, {"CLEAR"}), len(clean)),
        "review_rate_pct": pct(hits(rows, {"REVIEW"}), len(rows)),
        "verdicts": {v: hits(rows, {v}) for v in ("BLOCKED", "REVIEW", "CLEAR")},
        "seconds_mean": round(statistics.mean(secs), 3),
        "seconds_p95": secs[int(0.95 * (len(secs) - 1))],
        "by_group": {g: {v: hits(group(g), {v}) for v in ("BLOCKED", "REVIEW", "CLEAR")}
                     for g in ("listed", "chain", "control", "clean", "unknown")},
    }
    return out


def run_agent(deals: list[dict]) -> dict:
    """Full LangGraph flow (findings, checks, pause, auto-approve, report) on a few deals."""
    from app.workflows.screening_graph import compile_screening_workflow

    flow = compile_screening_workflow(checkpointer=InMemorySaver())
    findings = withheld = 0
    seconds = []
    for d in deals:
        cfg = {"configurable": {"thread_id": d["deal_id"]}}
        started = time.monotonic()
        flow.invoke({"deal": Deal.model_validate(d).model_dump()}, cfg)
        seconds.append(time.monotonic() - started)
        state = flow.invoke(Command(resume={"action": "approve", "officer": "evaluation"}), cfg)
        findings += len(state.get("findings", []))
        withheld += len(state.get("withheld", []))
    return {"agent_deals": len(deals), "findings_kept": findings, "findings_withheld": withheld,
            "findings_pass_pct": pct(findings, findings + withheld),
            "agent_seconds_to_pause_mean": round(statistics.mean(seconds), 3) if seconds else 0,
            "generated_by": state.get("generated_by", "") if deals else ""}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", type=int, default=10, help="deals to run through the full agent")
    args = parser.parse_args()
    settings = get_settings()
    path = settings.data_dir / "synthetic" / "demo_deals.csv"
    deals = list(csv.DictReader(path.open(encoding="utf-8")))
    for d in deals:
        d["amount"] = float(d["amount"])

    out_dir = settings.storage_dir / "evaluation"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = run_rules(deals)
    with (out_dir / "results.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    result = {"data_snapshot": settings.data_snapshot_date, **metrics(rows)}
    if args.agent:
        settings.storage_dir = out_dir          # keep evaluation reports apart from real ones
        picks = [d for g in ("listed", "chain", "control", "clean", "unknown")
                 for d in [x for x in deals if x["group"] == g][:2]][:args.agent]
        result |= run_agent(picks)
    (out_dir / "metrics.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
