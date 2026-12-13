"""Rules engine tests: the 50% rule, verdicts and scores. No Neo4j or OpenAI needed."""
from app.rules.fifty_percent import BLOCKED, LINKED, REVIEW, Link, propagate
from app.rules.verdict import EntityFacts, SupplierFacts, evaluate


def facts(supplier: str, links: list[Link], ofac: set[str] = frozenset(), other: set[str] = frozenset(),
          **extra) -> SupplierFacts:
    ids = {x for link in links for x in (link.owner, link.asset)} - {supplier}
    entities = {i: EntityFacts(i, is_sanctioned=i in ofac | other, ofac_sdn=i in ofac) for i in ids}
    return SupplierFacts(supplier=EntityFacts(supplier), entities=entities, live_links=links, **extra)


# ── 50% rule ────────────────────────────────────────────────────────────────

def test_raghav_example_two_blocked_quarter_owners_make_fifty():
    links = [Link("raghav", "A", 50, 50), Link("raghav", "B", 50, 50),
             Link("A", "alpha", 25, 25), Link("B", "alpha", 25, 25)]
    result = propagate(links, ["raghav"])
    assert result["A"].status == result["B"].status == BLOCKED
    assert result["alpha"].status == BLOCKED and result["alpha"].share_low == 50


def test_kestrel_adds_blocked_stakes_never_multiplies():
    links = [Link("orlov", "kestrel", 30, 30), Link("halvard", "kestrel", 25, 25), Link("orlov", "halvard", 60, 60)]
    result = propagate(links, ["orlov"])
    assert result["halvard"].status == BLOCKED
    assert result["kestrel"].share_low == 55          # 30 + 25, not 30 + 25×0.6 = 45


def test_unknown_share_goes_to_review():
    result = propagate([Link("listed", "x", None, None)], ["listed"])
    assert result["x"].status == REVIEW


def test_range_low_end_decides_blocked_vs_review():
    result = propagate([Link("s", "a", 50, 75), Link("s", "b", 25, 50)], ["s"])
    assert result["a"].status == BLOCKED
    assert result["b"].status == REVIEW


def test_minority_stake_is_linked_only():
    assert propagate([Link("s", "x", 10, 10)], ["s"])["x"].status == LINKED


def test_conflicting_totals_over_100_go_to_review():
    result = propagate([Link("s", "x", 80, 80), Link("y", "x", 60, 60)], ["s"], conflict_assets={"x"})
    assert result["x"].status == REVIEW


def test_ownership_loop_terminates():
    links = [Link("s", "a", 30, 30), Link("a", "b", 60, 60), Link("b", "a", 60, 60)]
    result = propagate(links, ["s"], max_depth=10)
    assert result["a"].status == LINKED   # only 30% from the listed owner; loop adds nothing blocked


def test_depth_limit_stops_at_three_levels():
    links = [Link("s", "l1", 100, 100), Link("l1", "l2", 100, 100), Link("l2", "l3", 100, 100),
             Link("l3", "l4", 100, 100)]
    result = propagate(links, ["s"], max_depth=3)
    assert result["l3"].status == BLOCKED and result["l3"].level == 3
    assert "l4" not in result


# ── Verdicts and scores ─────────────────────────────────────────────────────

def test_kestrel_verdict_blocked_with_score_96_and_chain():
    links = [Link("orlov", "kestrel", 30, 30), Link("halvard", "kestrel", 25, 25), Link("orlov", "halvard", 60, 60)]
    verdict = evaluate(facts("kestrel", links, ofac={"orlov"}))
    assert verdict.verdict == "BLOCKED" and verdict.risk_score == 96
    assert verdict.reasons[0].code == "ofac_50_rule"
    assert {(c.owner_id, c.asset_id) for c in verdict.chain} == {
        ("orlov", "kestrel"), ("halvard", "kestrel"), ("orlov", "halvard")}


def test_direct_listing_is_blocked_100():
    supplier_facts = facts("x", [])
    supplier_facts.supplier = EntityFacts("x", is_sanctioned=True, ofac_sdn=True)
    verdict = evaluate(supplier_facts)
    assert verdict.verdict == "BLOCKED" and verdict.risk_score == 100


def test_unknown_share_verdict_is_review():
    verdict = evaluate(facts("x", [Link("s", "x", None, None)], ofac={"s"}))
    assert verdict.verdict == "REVIEW" and verdict.reasons[0].code == "share_unknown"
    assert 40 <= verdict.risk_score <= 89


def test_non_us_owner_majority_is_review_not_blocked():
    verdict = evaluate(facts("x", [Link("eu_listed", "x", 60, 60)], other={"eu_listed"}))
    assert verdict.verdict == "REVIEW" and verdict.reasons[0].code == "other_regime_50"


def test_clean_supplier_is_clear_and_ended_links_only_raise_score():
    verdict = evaluate(facts("x", [Link("clean_owner", "x", 100, 100)], ended_links=1, ended_links_from_sanctioned=1))
    assert verdict.verdict == "CLEAR" and verdict.risk_score == 5
    assert verdict.ended_links_ignored == 1


def test_weak_name_match_forces_review():
    verdict = evaluate(facts("x", [], match_confidence=0.6))
    assert verdict.verdict == "REVIEW" and verdict.reasons[0].code == "weak_name_match"


def test_weak_match_to_listed_record_is_review_not_blocked():
    from app.rules.verdict import EntityFacts, SupplierFacts, evaluate
    facts = SupplierFacts(supplier=EntityFacts("S", "Quiana Trading", True, True), match_confidence=0.77)
    verdict = evaluate(facts)
    assert verdict.verdict == "REVIEW" and verdict.risk_score == 89
    assert [r.code for r in verdict.reasons][:2] == ["possible_match", "direct_listing"]
