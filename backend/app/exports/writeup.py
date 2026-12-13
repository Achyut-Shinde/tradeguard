"""Fixed-wording paragraphs for the PDF report.

Used when the drafted narrative has no text for a section (older reports, no model key, or a draft
that failed the checks), and for the method and glossary pages, which never change. Every figure
comes from `kpis.compute()`.
"""
from __future__ import annotations

COUNTRIES = {"ru": "Russia", "cn": "China", "in": "India", "kz": "Kazakhstan", "mn": "Mongolia", "by": "Belarus",
             "ir": "Iran", "kp": "North Korea", "sy": "Syria", "ae": "United Arab Emirates", "tr": "Turkey",
             "hk": "Hong Kong", "gb": "United Kingdom", "us": "United States", "de": "Germany", "cy": "Cyprus",
             "lu": "Luxembourg", "ua": "Ukraine", "ch": "Switzerland", "nl": "Netherlands", "vg": "British Virgin "
             "Islands", "mm": "Myanmar", "ve": "Venezuela", "cu": "Cuba", "sg": "Singapore", "am": "Armenia",
             "ge": "Georgia", "uz": "Uzbekistan", "kg": "Kyrgyzstan", "rs": "Serbia", "fr": "France", "it": "Italy"}

REGIMES = {"US": "United States", "UK": "United Kingdom", "EU": "European Union", "UN": "United Nations",
           "NZ": "New Zealand", "CA": "Canada", "AU": "Australia", "CH": "Switzerland", "JP": "Japan",
           "UA": "Ukraine", "OTHER": "Other", "Other": "Other"}

VERDICT_ACTION = {
    "BLOCKED": "The payment must not be released.",
    "REVIEW": "The payment should be held until the open points are resolved.",
    "CLEAR": "The payment may proceed under the bank's normal controls.",
}


def country_names(codes: list[str]) -> str:
    names = [COUNTRIES.get(c.lower(), c.upper()) for c in codes]
    return ", ".join(names) if names else "no country recorded"


def _pct(x) -> str:
    return f"{x:g}%"


def supplier_profile(record: dict, k: dict) -> str:
    s = record["screening"]
    deal, matched = s["deal"], s.get("matched") or {}
    if not matched:
        return (f"The supplier was entered as \"{deal['supplier_name']}\". No record in the sanctions and ownership "
                f"data matched this name closely enough (the minimum is 75%), so the screening could not confirm "
                f"who the supplier is. An unmatched supplier is not the same as a clean supplier: the bank should "
                f"confirm the legal name, country and registration number before relying on this result.")
    kind = (matched.get("schema") or "entity").lower()
    text = (f"The supplier was entered as \"{deal['supplier_name']}\" and matched to the {kind} record "
            f"\"{matched['name']}\" with {matched['confidence']:.0%} confidence, based on its "
            f"{matched.get('matched_on') or 'name'}. The record is linked to {country_names(k['countries'])}. ")
    if k["candidates"] > 1:
        text += (f"{k['candidates'] - 1} other similar name(s) were found and ranked lower; where two candidates "
                 f"score the same, the screening takes the riskier one. ")
    if k["supplier_listed"]:
        text += (f"The record itself carries {k['supplier_listings']} sanctions listing(s), which on its own decides "
                 f"the verdict.")
    else:
        text += "The record itself is not on a sanctions list, so the result depends on who owns it."
    if (matched.get("confidence") or 1) < 0.85:
        text += (" Because the name match is below 85%, a weak match can never block a payment on its own; it "
                 "sends the case to review instead.")
    return text


def verdict_rationale(record: dict, k: dict) -> str:
    v = record["screening"]["verdict"]
    reasons = " ".join(r["text"] for r in v["reasons"])
    text = (f"The rules engine returned {k['verdict']} with a risk score of {k['risk_score']} out of 100. {reasons} ")
    if k["supplier_listed"]:
        return text + ("Because the supplier itself is listed, the verdict does not depend on its owners and the "
                       "US 50% ownership calculation is not needed; the owners are still described below for "
                       "context. " + VERDICT_ACTION[k["verdict"]])
    text += (f"Under the US 50% rule, a company is treated as blocked when one or more blocked persons own 50% or "
             f"more of it, directly or through other companies, and their shares are added together. For this "
             f"supplier the confirmed blocked share is {_pct(k['blocked_low'])}")
    if k["blocked_high"] > k["blocked_low"]:
        text += (f", and it could reach {_pct(k['blocked_high'])} if the unknown or ranged shares turn out to be "
                 f"high")
    text += ". "
    if k["unknown_links"]:
        text += (f"{k['unknown_links']} ownership link(s) have no stated percentage; the rules never treat an "
                 f"unknown share as zero. ")
    text += VERDICT_ACTION[k["verdict"]]
    return text


def ownership_fallback(record: dict, k: dict) -> str:
    tree = record.get("owner_tree", [])
    if not tree:
        return ("No live ownership links above this supplier are recorded in the data, so no owner could be checked "
                "against the sanctions lists. Missing ownership information is a gap, not evidence that the "
                "supplier is clean.")
    sid = (record["screening"].get("matched") or {}).get("id", "")
    direct = [t for t in tree if t["asset"] == sid]
    parts = [f"{t['owner_name']} ({'unknown share' if t['pct_low'] is None else _pct(t['pct_low'])})"
             for t in direct[:8]]
    text = (f"The data shows {k['owners']} owner(s) across {k['depth']} level(s) above the supplier. "
            f"The direct owners are {', '.join(parts) or 'not recorded'}. ")
    if k["listed_owners"] or k["blocked_owners"]:
        text += (f"{k['listed_owners']} owner(s) in this network are on a sanctions list and {k['blocked_owners']} "
                 f"are blocked through their own owners. ")
    text += "Only live links are counted; ended links are kept as history and never used in the 50% calculation."
    return text


def sanctions_exposure(record: dict, k: dict) -> str:
    if not k["listings"]:
        return ("No sanctions listing was found for the supplier or for any owner within three ownership levels. "
                "This covers the lists included in the data snapshot; it does not cover lists added later.")
    regimes = ", ".join(f"{REGIMES.get(r, r)} ({n})" for r, n in list(k["regimes"].items())[:6])
    text = (f"The screening found {k['listings']} distinct listing(s) under {len(k['regimes'])} sanctions "
            f"regime(s) and {k['programmes']} programme(s): {regimes}. ")
    if k["supplier_listings"]:
        text += f"{k['supplier_listings']} of these name the supplier itself. "
    else:
        text += "None of them names the supplier itself; they concern its owners. "
    text += ("Listings from several authorities raise the risk for banks that clear payments in more than one "
             "currency, because each authority applies its own rules and exemptions.")
    return text


def risk_assessment(record: dict, k: dict) -> str:
    level = {"BLOCKED": "high", "REVIEW": "elevated", "CLEAR": "low"}[k["verdict"]]
    text = (f"Overall, the sanctions risk for this payment is {level}. The screening raised {k['risk_flags']} risk "
            f"flag(s) and {k['mitigating']} mitigating point(s); {k['high']} finding(s) are rated High materiality. ")
    if k["verdict"] == "BLOCKED":
        text += ("A blocked result is a legal stop, not a judgement call: releasing the payment could breach "
                 "sanctions law. ")
    elif k["verdict"] == "REVIEW":
        text += ("The link to a sanctioned party is real, but the facts are incomplete or uncertain, so a person "
                 "must look at the evidence before any payment is made. ")
    else:
        text += "No sanctioned owner was found within three levels, and the supplier itself is not listed. "
    if k["trade_alerts"]:
        text += "The goods in this deal are on the high-risk list, which adds export-control exposure. "
    return text.strip()


def conclusion(record: dict, k: dict) -> str:
    final = record.get("final_verdict") or k["verdict"]
    d = record.get("decision", {})
    text = (f"Based on the records available on the data snapshot date, the screening result is {k['verdict']}. "
            f"{VERDICT_ACTION[k['verdict']]} ")
    if d.get("action") == "override":
        text += f"The officer changed the final decision to {final}, giving this reason: {d.get('reason') or '—'}. "
    else:
        text += f"The officer approved this result, so the final decision is {final}. "
    text += ("This report supports the officer's judgement; it does not replace it, and it is not legal advice.")
    return text


METHOD = [
    ("Data", "Sanctions lists, ownership links and company records come from OpenSanctions (default collection), "
             "taken on the data snapshot date shown on every page. Each fact keeps its source, dates and reference "
             "so that it can be traced back."),
    ("Matching the supplier", "The supplier name is compared with every company name and alias. Matches below "
                              "75% are rejected, matches below 85% are treated as weak and can only lead to "
                              "Review, and ties are resolved towards the riskier record."),
    ("Walking the ownership", "Live ownership links are followed upwards for up to three levels. Ended links are "
                              "kept as history but never counted."),
    ("The 50% rule", "A company is blocked when blocked owners hold 50% or more of it in total. Shares are added, "
                     "not multiplied: 25% held through a blocked company counts as 25%. Unknown, zero, ranged or "
                     "conflicting shares are never treated as clean; they lead to Review."),
    ("Verdict and score", "Blocked (score 90–100): the supplier is listed or blocked owners hold 50% or more. "
                          "Review (40–89): a link exists but the share is unknown, conflicting or the match is weak. "
                          "Clear (0–39): no sanctioned owner within three levels."),
    ("Written text and checks", "The written sections are drafted by the assistant from the retrieved records "
                                "only. Automatic checks reject any finding whose names, references or percentages "
                                "do not match the records; rejected text is withheld or replaced with standard "
                                "wording. The rules, never the text, decide the verdict."),
    ("Human decision", "A compliance officer reviews every report and approves or changes the verdict. The "
                       "decision, its reason and the time are stored in the audit log."),
]

GLOSSARY = [
    ("OFAC SDN", "The US Treasury's Specially Designated Nationals list."),
    ("50% rule", "US guidance: companies 50% or more owned by blocked persons are blocked too."),
    ("Blocked share", "Total share held by blocked owners, added across all paths."),
    ("Live link", "An ownership link with no end date in the records."),
    ("Materiality", "How much a finding matters to the decision: High, Medium or Low."),
]
