"""Per-deal verdict: BLOCKED / REVIEW / CLEAR, decided only by fixed rules.

Input is `SupplierFacts`: the supplier, the entities above it and the live links between them
(Phase 3 retrieval fills this from Neo4j). The LLM never sees a number it did not get from here.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.rules import risk_score
from app.rules.fifty_percent import BLOCKED, LINKED, REVIEW, Link, Status, propagate
from app.schemas.verdict import ChainLink, Reason, Verdict

WEAK_MATCH = 0.85   # name-match confidence below this → REVIEW
MIN_MATCH = 0.75    # below this the best candidate is not treated as the supplier at all (no_record)


@dataclass
class EntityFacts:
    id: str
    name: str = ""
    is_sanctioned: bool = False     # on any sanctions list (OpenSanctions topic `sanction`)
    ofac_sdn: bool = False          # on the US OFAC SDN list (seeds the 50% rule)


@dataclass
class SupplierFacts:
    supplier: EntityFacts
    entities: dict[str, EntityFacts] = field(default_factory=dict)  # everyone above the supplier
    live_links: list[Link] = field(default_factory=list)
    conflict_assets: set[str] = field(default_factory=set)          # owners add up to > 100%
    ended_links: int = 0
    ended_links_from_sanctioned: int = 0
    risk_topics: list[str] = field(default_factory=list)            # e.g. export.control, debarment
    match_confidence: float = 1.0
    trade_alerts: list[str] = field(default_factory=list)           # e.g. high-risk HS code


def _chain(supplier_id: str, statuses: dict[str, Status]) -> list[ChainLink]:
    """Links that count, walking up from the supplier through blocked/review owners."""
    chain, seen, todo = [], set(), [supplier_id]
    while todo:
        asset = todo.pop()
        status = statuses.get(asset)
        if status is None or asset in seen:
            continue
        seen.add(asset)
        for link in status.owners:
            owner_status = statuses[link.owner].status if link.owner in statuses else "UNKNOWN"
            chain.append(ChainLink(owner_id=link.owner, asset_id=link.asset, pct_low=link.pct_low,
                                   pct_high=link.pct_high, owner_status=owner_status))
            todo.append(link.owner)
    return chain


def _fmt(share: float) -> str:
    return f"{round(share, 2):g}%"


def _evaluate(facts: SupplierFacts, max_depth: int, snapshot: str) -> Verdict:
    sid = facts.supplier.id
    everyone = {sid: facts.supplier, **facts.entities}
    ofac = propagate(facts.live_links, [e.id for e in everyone.values() if e.ofac_sdn], max_depth,
                     facts.conflict_assets)
    any_list = propagate(facts.live_links, [e.id for e in everyone.values() if e.is_sanctioned], max_depth,
                         facts.conflict_assets)
    base = dict(supplier_id=sid, data_snapshot=snapshot, ended_links_ignored=facts.ended_links,
                unknown_share_links=sum(1 for link in facts.live_links if link.pct_low is None),
                trade_alerts=facts.trade_alerts)
    extra = len(facts.trade_alerts)
    reasons: list[Reason] = []
    if facts.match_confidence < WEAK_MATCH:
        reasons.append(Reason(code="weak_name_match",
                              text=f"Name match confidence is {facts.match_confidence:.0%}; confirm the identity."))

    # 1. The supplier itself is listed.
    if facts.supplier.is_sanctioned:
        which = "the US OFAC SDN list" if facts.supplier.ofac_sdn else "a sanctions list"
        return Verdict(**base, verdict="BLOCKED", risk_score=risk_score.blocked_score(100, True),
                       reasons=[Reason(code="direct_listing", text=f"The supplier itself is on {which}."), *reasons])

    us = ofac.get(sid)
    other = any_list.get(sid)

    # 2. US 50% rule: blocked owners hold 50% or more.
    if us and us.status == BLOCKED:
        return Verdict(**base, verdict="BLOCKED", risk_score=risk_score.blocked_score(us.share_low, False),
                       blocked_share_low=us.share_low, blocked_share_high=us.share_high,
                       chain=_chain(sid, ofac),
                       reasons=[Reason(code="ofac_50_rule",
                                       text=f"OFAC-blocked owners hold {_fmt(us.share_low)} in total "
                                            f"(threshold 50%), reached {us.level} level(s) up."), *reasons])

    # 3. Could be 50% or more, but shares are unknown, ranged or conflicting.
    if us and us.status == REVIEW:
        code, text = ("owners_over_100", "Ownership records add up to more than 100%; the data conflicts.") \
            if us.conflict else ("share_unknown",
                                 f"Blocked owners hold at least {_fmt(us.share_low)} and possibly "
                                 f"{_fmt(us.share_high)}; some shares are unknown or given as a range.")
        return Verdict(**base, verdict="REVIEW", risk_score=risk_score.review_score(us.share_high, extra),
                       blocked_share_low=us.share_low, blocked_share_high=us.share_high,
                       chain=_chain(sid, ofac), reasons=[Reason(code=code, text=text), *reasons])

    # 4. Other regimes (EU, UK, UN, ...) would reach 50% → human review.
    if other and other.status in (BLOCKED, REVIEW):
        return Verdict(**base, verdict="REVIEW", risk_score=risk_score.review_score(other.share_high, extra),
                       blocked_share_low=other.share_low, blocked_share_high=other.share_high,
                       chain=_chain(sid, any_list),
                       reasons=[Reason(code="other_regime_50",
                                       text=f"Owners listed by non-US authorities hold {_fmt(other.share_low)}"
                                            f"–{_fmt(other.share_high)}; the US 50% rule does not apply "
                                            "to them, but other regimes may."), *reasons])

    # 5. A sanctioned owner exists, but with a clear minority stake.
    minority = us if us and us.status == LINKED else other if other and other.status == LINKED else None
    if minority:
        return Verdict(**base, verdict="REVIEW", risk_score=risk_score.review_score(minority.share_high, extra),
                       blocked_share_low=minority.share_low, blocked_share_high=minority.share_high,
                       chain=_chain(sid, ofac if minority is us else any_list),
                       reasons=[Reason(code="minority_sanctioned_owner",
                                       text=f"A sanctioned owner holds {_fmt(minority.share_high)}, "
                                            "below 50%."), *reasons])

    # 6. Weak name match alone still needs a human.
    if facts.match_confidence < WEAK_MATCH:
        return Verdict(**base, verdict="REVIEW", risk_score=risk_score.review_score(0, extra), reasons=reasons)

    # 7. Nothing found within max_depth levels.
    alerts = len(facts.risk_topics) + (1 if facts.ended_links_from_sanctioned else 0) + extra
    reasons = [Reason(code="no_sanctioned_owner",
                      text=f"No sanctioned owner found within {max_depth} ownership levels.")]
    if facts.ended_links_from_sanctioned:
        reasons.append(Reason(code="past_sanctioned_owner",
                              text="A sanctioned party owned a stake in the past (link has ended)."))
    if facts.risk_topics:
        reasons.append(Reason(code="risk_tags", text="Other risk tags: " + ", ".join(facts.risk_topics)))
    for alert in facts.trade_alerts:
        reasons.append(Reason(code="trade_alert", text=alert))
    return Verdict(**base, verdict="CLEAR", risk_score=risk_score.clear_score(alerts), reasons=reasons)


def evaluate(facts: SupplierFacts, max_depth: int = 3, snapshot: str = "") -> Verdict:
    """Apply the rules. A weak name match can't block on its own: a BLOCKED result becomes
    REVIEW 89 ("possible match"), so the payment is held until the officer confirms the identity."""
    verdict = _evaluate(facts, max_depth, snapshot)
    if verdict.verdict == "BLOCKED" and facts.match_confidence < WEAK_MATCH:
        verdict.verdict, verdict.risk_score = "REVIEW", risk_score.review_score(100)
        verdict.reasons.insert(0, Reason(code="possible_match", text=(
            "Possible match to a blocked party: the matched record would be BLOCKED, but the name match is weak. "
            "Hold the payment and confirm the supplier's identity.")))
    return verdict


def no_record_verdict(trade_alerts: list[str] | None = None, snapshot: str = "", nearest: str = "") -> Verdict:
    """The supplier matches no record: not on any list in the data, but its owners are unverified."""
    alerts = trade_alerts or []
    reasons = [Reason(code="no_record",
                      text="No matching record in the sanctions and ownership data, so the supplier is on no "
                           "list covered. Its owners could not be checked; ask for a shareholder list if unsure."
                           + (f" Nearest name in the data (not a match): {nearest}." if nearest else ""))]
    reasons += [Reason(code="trade_alert", text=a) for a in alerts]
    return Verdict(supplier_id="", verdict="CLEAR", risk_score=min(39, 10 + 5 * len(alerts)), reasons=reasons,
                   trade_alerts=alerts, data_snapshot=snapshot)
