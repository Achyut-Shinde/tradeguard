"""Turn the retrieved facts into findings: LLM (GraphRAG step) or a fixed template when no key is set.

The LLM receives the facts as JSON (verdict, chain with record IDs, listings, approved lessons,
unreviewed suggested links) and explains them. It never decides the verdict.
"""
from __future__ import annotations

import json

from app.core.llm import load_prompt
from app.schemas.deal import ScreeningResult
from app.schemas.findings import Critique, Finding, FindingSet, ReportNarrative

QUESTIONS = {
    "share_unknown": "Please provide a certified shareholder register listing every owner above 10% with percentages.",
    "owners_over_100": "Please provide a current registry extract; the ownership records we hold add up to more than 100%.",
    "ambiguous_name": "Please provide the supplier's registration or trade-licence number to confirm its identity.",
    "possible_match": "Please provide the supplier's registration number and registered address.",
    "weak_name_match": "Please confirm the supplier's full legal name, country and registration number.",
    "minority_sanctioned_owner": "Please describe the sanctioned shareholder's role and any control rights.",
    "trade_alert": "Please provide an end-use / end-user certificate for the goods.",
    "no_record": "Please provide a shareholder list so ownership can be verified.",
}


def signals_for(result: ScreeningResult) -> list[str]:
    """Reason codes of the verdict (+ multi_level_chain) — the vocabulary past-case lessons use."""
    if not result.verdict:
        return []
    signals = [r.code for r in result.verdict.reasons]
    if any(c.owner_status == "BLOCKED" for c in result.verdict.chain):
        signals.append("multi_level_chain")
    return sorted(set(signals))


def facts_payload(result: ScreeningResult, patterns: list[dict], suggested: list[dict],
                  tree: list[dict] | None = None) -> dict:
    """The GraphRAG context: compact facts with IDs the LLM may cite."""
    v = result.verdict
    return {
        "deal": {ref: getattr(result.deal, name) for ref, name in result.deal.field_refs().items()},
        "matched_record": result.matched.model_dump(by_alias=True) if result.matched else None,
        "verdict": v.model_dump(exclude={"chain"}) if v else None,
        "ownership_chain": [c.model_dump() for c in v.chain] if v else [],
        "ownership_records": [e.model_dump() for e in result.link_evidence],
        "entities": {i: e.model_dump(by_alias=True) for i, e in result.entities.items()},
        "listings": [l.model_dump() for l in result.listings],
        "approved_past_case_lessons": patterns,
        "unreviewed_suggested_links": suggested,
        "all_live_owners_up_to_3_levels": tree or [],
        "how_to_read": {
            "buyer": "the bank's own customer who wants to pay the supplier; not screened here",
            "risk_score_bands": "CLEAR 0-39, REVIEW 40-89, BLOCKED 90-100",
            "other_name_candidates": [c.name for c in result.candidates if not result.matched
                                      or c.id != result.matched.id][:4],
            "blocked_share_when_supplier_listed": "if the supplier itself is listed, the 50% sum is not needed "
                                                  "and blocked_share values of 0 mean 'not calculated', not "
                                                  "'owners are clean'",
            "ownership_sources": "ownership_chain and ownership_records list only links counted by the 50% "
                                 "rule, so they are empty when nothing counts (for example when the supplier "
                                 "itself is listed) - that is normal, not missing data; "
                                 "all_live_owners_up_to_3_levels lists every live owner found",
            "writing": "never write these field names in the text; say 'confirmed blocked share', 'possible "
                       "blocked share', 'counted ownership links' or 'live owners' instead",
        },
    }


def llm_findings(llm, payload: dict, feedback: list[str], previous: list[dict]) -> FindingSet:
    user = {"facts": payload}
    if feedback:
        user |= {"previous_draft": previous, "fix_these_problems": feedback}
    return llm.with_structured_output(FindingSet).invoke([
        ("system", load_prompt("findings")),
        ("user", "UNTRUSTED FACTS (JSON):\n" + json.dumps(user, ensure_ascii=False, default=str))])


def llm_critique(llm, payload: dict, findings: list[dict]) -> Critique:
    return llm.with_structured_output(Critique).invoke([
        ("system", load_prompt("critic")),
        ("user", "UNTRUSTED FACTS AND DRAFT (JSON):\n" +
         json.dumps({"facts": payload, "findings": findings}, ensure_ascii=False, default=str))])


def _pct(value: float) -> str:
    return f"{value:g}%"


def template_findings(result: ScreeningResult, patterns: list[dict]) -> FindingSet:
    """No-LLM fallback: one fixed-wording finding per verdict reason. Every ID and number comes from the facts."""
    v = result.verdict
    sid = result.matched.id if result.matched else "D-02"
    sanctioned = [i for i, e in result.entities.items() if e.is_sanctioned and i != sid]
    listing_ids = [l.listing_id for l in result.listings]
    record_ids = [r for e in result.link_evidence for r in e.record_ids][:6]
    findings: list[Finding] = []

    def add(topic, kind, title, text, evidence, materiality):
        findings.append(Finding(id=f"F{len(findings) + 1}", topic=topic, type=kind, title=title, explanation=text,
                                evidence_ids=[e for e in evidence if e] or ["D-02"], materiality=materiality))

    for reason in v.reasons:
        code = reason.code
        if code == "direct_listing":
            add("direct_list_match", "risk_flag", "Supplier is itself on a sanctions list", reason.text,
                [sid, *listing_ids[:3]], "High")
        elif code == "ofac_50_rule":
            add("ownership_and_control", "risk_flag", f"Blocked owners hold {_pct(v.blocked_share_low)} of the supplier",
                reason.text + " Shares of blocked owners are added, never multiplied.",
                [sid, *sanctioned[:3], *record_ids], "High")
        elif code in ("share_unknown", "owners_over_100"):
            add("data_gaps", "risk_flag", "Blocked share cannot be confirmed", reason.text,
                [sid, *sanctioned[:3], *record_ids], "High" if v.blocked_share_high >= 50 else "Medium")
        elif code == "other_regime_50":
            add("other_regimes", "risk_flag", "Majority owners are listed by non-US authorities", reason.text,
                [sid, *sanctioned[:3], *listing_ids[:3]], "Medium")
        elif code == "minority_sanctioned_owner":
            add("ownership_and_control", "risk_flag", "Sanctioned minority owner", reason.text,
                [sid, *sanctioned[:3], *record_ids], "Medium")
        elif code == "possible_match":
            add("direct_list_match", "risk_flag", "Possible match to a blocked party", reason.text,
                ["D-02", sid, *listing_ids[:2]], "High")
        elif code in ("ambiguous_name", "weak_name_match"):
            add("data_gaps", "risk_flag", "Supplier identity not confirmed", reason.text, ["D-02", sid], "Medium")
        elif code == "trade_alert":
            add("product_risk", "risk_flag", "High-risk goods", reason.text, ["D-06", "D-05"], "Medium")
        elif code == "past_sanctioned_owner":
            add("ownership_history", "mitigating_factor", "Past sanctioned stake has ended", reason.text, [sid], "Low")
        elif code == "risk_tags":
            add("other_regimes", "risk_flag", "Other risk tags on the supplier", reason.text, [sid], "Medium")
        elif code in ("no_sanctioned_owner", "no_record"):
            add("ownership_and_control", "mitigating_factor", "No sanctioned owner found", reason.text,
                [sid, "D-02"], "Low")
    if result.trade_alerts and not any(r.code == "trade_alert" for r in v.reasons):
        add("product_risk", "risk_flag", "High-risk goods", "; ".join(result.trade_alerts), ["D-06", "D-05"], "Medium")
    for p in patterns:
        add("past_case_patterns", "risk_flag" if p["recommended_action"] != "clear" else "mitigating_factor",
            f"Past case {p['case_id']}: {p['title']}", f"Approved lesson: {p['lesson']}", [p["id"]], "Medium")

    codes = {r.code for r in v.reasons} | ({"trade_alert"} if result.trade_alerts else set())
    questions = [q for code, q in QUESTIONS.items() if code in codes][:3]
    summary = (f"Rule-based verdict {v.verdict} (score {v.risk_score}). " + " ".join(r.text for r in v.reasons[:2]))
    return FindingSet(findings=findings, open_questions=questions, summary=summary,
                      narrative=template_narrative(result, patterns))


def template_narrative(result: ScreeningResult, patterns: list[dict]) -> ReportNarrative:
    """No-LLM narrative assembled from the rule texts (fixed wording, facts only)."""
    v, deal = result.verdict, result.deal
    name = result.matched.name if result.matched else deal.supplier_name
    risks = [r.text for r in v.reasons if r.code not in ("no_sanctioned_owner", "no_record", "past_sanctioned_owner")]
    calm = [r.text for r in v.reasons if r.code in ("no_sanctioned_owner", "no_record", "past_sanctioned_owner")]
    if v.chain:
        steps = [f"{result.entities[c.owner_id].name if c.owner_id in result.entities else c.owner_id} "
                 f"({c.owner_status}) holds "
                 f"{'an unknown share' if c.pct_low is None else _pct(c.pct_low)} of "
                 f"{result.entities[c.asset_id].name if c.asset_id in result.entities else c.asset_id}"
                 for c in v.chain[:8]]
        ownership = "Counted ownership links: " + "; ".join(steps) + "."
    else:
        ownership = "No ownership link to a sanctioned party counts towards the 50% rule for this supplier."
    actions = {"BLOCKED": ["Do not release the payment and stop any related transactions.",
                           "Escalate the case to the sanctions team the same day.",
                           "File this report and the decision in the case record.",
                           "Check whether a regulatory report is required for the blocked payment."],
               "REVIEW": ["Hold the payment until the open questions are answered.",
                          "Ask the supplier for the documents listed in this report.",
                          "Re-screen once the documents arrive and record the outcome.",
                          "Escalate to the sanctions team if the documents are not provided."],
               "CLEAR": ["The payment may proceed under the bank's normal controls.",
                         "Keep this report on file with the payment record.",
                         "Re-screen the supplier for later payments, as lists and ownership change."]}[v.verdict]
    limits = [f"The data snapshot is dated {v.data_snapshot}; listings or ownership changes after that date are "
              f"not reflected.",
              "Only live ownership links up to three levels above the supplier are counted.",
              "The records contain no addresses, directors or trade documents, so control through other means "
              "cannot be checked."]
    if v.unknown_share_links:
        limits.append(f"{v.unknown_share_links} ownership link(s) above the supplier have no stated share.")
    return ReportNarrative(
        executive_summary=(f"The supplier {deal.supplier_name} was matched to the record {name}. "
                           f"The rules engine returned {v.verdict} with a risk score of {v.risk_score}. "
                           + (risks[0] if risks else (calm[0] if calm else ""))),
        ownership_explanation=ownership, risk_drivers=risks or ["No risk driver found."], mitigating_points=calm,
        recommended_actions=actions, data_limitations=limits)


def owner_tree(links: list[dict], entities: dict, chain: list, cap: int = 40) -> list[dict]:
    """Live ownership links above the supplier, with names and a status colour key, for the report diagram."""
    counted = {(c["owner_id"], c["asset_id"]): c["owner_status"] for c in chain}
    names = {l["owner"]: l["owner_name"] for l in links} | {i: e["name"] for i, e in entities.items()}
    tree = []
    for l in links[:cap]:
        status = counted.get((l["owner"], l["asset"])) or ("LISTED" if l["owner_sanctioned"] else "OTHER")
        tree.append({"owner": l["owner"], "owner_name": names.get(l["owner"], l["owner"]), "asset": l["asset"],
                     "asset_name": names.get(l["asset"], l["asset"]), "pct_low": l["low"], "pct_high": l["high"],
                     "status": status, "ofac_sdn": bool(l["owner_sdn"])})
    return tree
