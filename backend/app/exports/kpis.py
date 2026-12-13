"""Key performance indicators for one screening report.

Pure functions over the saved report record (no database, no model): every number in the KPI
scorecard is counted here from the rule results, so the PDF never relies on the model for figures.
"""
from __future__ import annotations

from collections import Counter, defaultdict

RED, AMBER, GREEN, NEUTRAL = "red", "amber", "green", "neutral"


def levels(tree: list[dict], supplier: str) -> dict[str, int]:
    """Level of every owner above the supplier (1 = direct owner), up to 3 levels."""
    owners_of = defaultdict(list)
    for t in tree:
        owners_of[t["asset"]].append(t["owner"])
    level, frontier = {supplier: 0}, [supplier]
    while frontier:
        nxt = []
        for node in frontier:
            for owner in owners_of[node]:
                if owner not in level and level[node] < 3:
                    level[owner] = level[node] + 1
                    nxt.append(owner)
        frontier = nxt
    return level


def unique_listings(record: dict) -> list[dict]:
    """One row per listed party / authority / programme."""
    seen, out = set(), []
    for l in record["screening"].get("listings", []):
        key = (l["entity_id"], l["authority"], l.get("program"))
        if key not in seen:
            seen.add(key)
            out.append(l)
    return out


def compute(record: dict) -> dict:
    """All figures used by the cover tiles, the scorecard and the written sections."""
    s, v = record["screening"], record["screening"]["verdict"]
    matched = s.get("matched") or {}
    sid = matched.get("id", "")
    tree = record.get("owner_tree", [])
    lv = levels(tree, sid)
    owners = {t["owner"] for t in tree}
    listed = {t["owner"] for t in tree if t["status"] == "LISTED"}
    blocked = {t["owner"] for t in tree if t["status"] == "BLOCKED"}
    sdn = {t["owner"] for t in tree if t.get("ofac_sdn")}
    direct = [t for t in tree if t["asset"] == sid]
    direct_known = [t for t in direct if t["pct_low"] is not None]
    listings = unique_listings(record)
    supplier_listings = [l for l in listings if l["entity_id"] == sid]
    findings = record.get("findings", [])
    withheld = record.get("withheld", [])
    codes = [r["code"] for r in v["reasons"]]
    per_level = Counter(lvl for node, lvl in lv.items() if node != sid)
    sanctioned_per_level = Counter(lv[o] for o in listed | blocked if o in lv)
    return {
        "verdict": v["verdict"],
        "risk_score": v["risk_score"],
        "reason_codes": codes,
        "supplier_listed": "direct_listing" in codes or bool(matched.get("is_sanctioned")),
        "match_confidence": matched.get("confidence"),
        "matched_on": matched.get("matched_on", ""),
        "candidates": len(s.get("candidates", [])),
        "countries": matched.get("countries", []),
        "blocked_low": v["blocked_share_low"],
        "blocked_high": v["blocked_share_high"],
        "owners": len(owners),
        "direct_owners": len(direct),
        "direct_disclosed": round(min(100.0, sum(t["pct_low"] for t in direct_known)), 1) if direct_known else None,
        "listed_owners": len(listed),
        "blocked_owners": len(blocked),
        "sdn_owners": len(sdn),
        "depth": max(lv.values() or [0]),
        "per_level": dict(sorted(per_level.items())),
        "sanctioned_per_level": dict(sanctioned_per_level),
        "unknown_links": v["unknown_share_links"],
        "ended_ignored": v["ended_links_ignored"],
        "counted_links": len(v["chain"]),
        "listings": len(listings),
        "supplier_listings": len(supplier_listings),
        "authorities": dict(Counter(l["authority"] for l in listings).most_common()),
        "regimes": dict(Counter(l.get("regime") or "Other" for l in listings).most_common()),
        "programmes": len({l.get("program") for l in listings if l.get("program")}),
        "trade_alerts": len(v.get("trade_alerts") or s.get("trade_alerts") or []),
        "findings": len(findings),
        "risk_flags": sum(f["type"] == "risk_flag" for f in findings),
        "mitigating": sum(f["type"] == "mitigating_factor" for f in findings),
        "high": sum(f["materiality"] == "High" for f in findings),
        "materiality": dict(Counter(f["materiality"] for f in findings)),
        "withheld": len(withheld),
        "conflict": "owners_over_100" in codes,
        "patterns": len(record.get("patterns_used", [])),
        "leads": len(record.get("suggested_links", [])),
        "seconds": round(sum(record.get("timings", {}).values()), 1),
    }


def _pct(x) -> str:
    return "—" if x is None else f"{x:g}%"


def scorecard(k: dict) -> list[tuple[str, str, str, str, str]]:
    """Rows: (indicator, value, benchmark, rating, what it means)."""
    verdict_rating = {"BLOCKED": RED, "REVIEW": AMBER, "CLEAR": GREEN}[k["verdict"]]
    conf = k["match_confidence"]
    rows = [
        ("Risk score", f"{k['risk_score']} / 100", "Clear 0–39 · Review 40–89 · Blocked 90–100", verdict_rating,
         f"Places the supplier in the {k['verdict'].title()} band."),
        ("Supplier on a sanctions list", "Yes" if k["supplier_listed"] else "No", "No", RED if k["supplier_listed"]
         else GREEN, "A listed supplier is blocked whatever its owners."),
        ("Name-match confidence", "no record" if conf is None else f"{conf:.0%}", "≥ 85% strong · 75–85% weak",
         NEUTRAL if conf is None else (GREEN if conf >= 0.85 else AMBER),
         "How closely the supplier name matches the record."),
        ("Blocked ownership share (confirmed)", _pct(k["blocked_low"]), "below 50%",
         RED if k["blocked_low"] >= 50 else (AMBER if k["blocked_low"] > 0 else GREEN),
         "Shares of blocked owners, added together."),
        ("Blocked ownership share (possible)", _pct(k["blocked_high"]), "below 50%",
         RED if k["blocked_low"] >= 50 else (AMBER if k["blocked_high"] >= 50 else GREEN),
         "Upper bound if unknown or ranged shares are high."),
    ]
    if k["supplier_listed"]:      # the listing decides; the rules do not run the 50% sum
        rows[3:5] = [("Blocked ownership share", "not needed", "below 50%", NEUTRAL,
                      "Not calculated: the supplier's own listing already decides the verdict.")]
    rows += [
        ("Owners checked (3 levels)", str(k["owners"]), "—", NEUTRAL,
         f"{k['direct_owners']} direct owner(s); {k['depth']} level(s) found."),
        ("Sanctioned owners in the network", str(k["listed_owners"] + k["blocked_owners"]), "0",
         RED if k["listed_owners"] + k["blocked_owners"] else GREEN,
         f"{k['listed_owners']} listed, {k['blocked_owners']} blocked through their own owners."),
        ("Owners on the US OFAC SDN list", str(k["sdn_owners"]), "0", RED if k["sdn_owners"] else GREEN,
         "SDN owners are the seeds of the US 50% rule."),
        ("Direct ownership disclosed", _pct(k["direct_disclosed"]), "close to 100%",
         NEUTRAL if k["direct_disclosed"] is None else (GREEN if k["direct_disclosed"] >= 75 else AMBER),
         "Sum of the stated shares of direct owners."),
        ("Links with unknown share", str(k["unknown_links"]), "0", AMBER if k["unknown_links"] else GREEN,
         "Unknown is never treated as clean."),
        ("Sanctions listings found", str(k["listings"]), "0", RED if k["listings"] else GREEN,
         f"{len(k['regimes'])} regime(s), {k['programmes']} programme(s)."),
        ("High-risk goods alerts", str(k["trade_alerts"]), "0", AMBER if k["trade_alerts"] else GREEN,
         "Goods on the watch list for this deal."),
        ("Ended ownership links ignored", str(k["ended_ignored"]), "—", NEUTRAL,
         "History only; never used in the 50% rule."),
        ("Findings (risk / mitigating)", f"{k['risk_flags']} / {k['mitigating']}", "—",
         RED if k["high"] else (AMBER if k["risk_flags"] else GREEN), f"{k['high']} rated High materiality."),
        ("Findings passing automatic checks", f"{k['findings']} of {k['findings'] + k['withheld']}", "all",
         GREEN if not k["withheld"] else AMBER, "Every name and number is checked against the records."),
    ]
    if k["conflict"]:
        rows.insert(9, ("Ownership records agree", "No", "Yes", AMBER, "Recorded owners add up to more than 100%."))
    return rows
