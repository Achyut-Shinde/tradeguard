"""Cleaning rule tests on tiny hand-made tables."""
import math

import pandas as pd

from app.indexing.cleaning import CleanStats, clean_ownership, find_conflict_assets

COLUMNS = ["owner_id", "asset_id", "percentage_raw", "pct_low", "pct_high", "start_date", "end_date", "role",
           "source_datasets", "ownership_record_id"]


def table(*rows) -> pd.DataFrame:
    return pd.DataFrame([dict(zip(COLUMNS, r)) for r in rows], columns=COLUMNS)


def row(owner, asset, raw="", lo="", hi="", start="", role="", src="ds", rec=None):
    return (owner, asset, raw, lo, hi, start, "", role, src, rec or f"{owner}-{asset}-{raw}")


def test_duplicates_keep_higher_pct_and_flag_disagreement():
    stats = CleanStats()
    owns, _ = clean_ownership(table(row("o", "a", "30", "30", "30"), row("o", "a", "40", "40", "40", src="ds2")),
                              "live", "2026-12-11", stats)
    assert len(owns) == 1
    link = owns.iloc[0]
    assert link["pct_low"] == 40 and "sources_disagree" in link["flags"]
    assert link["sources"] == ["ds", "ds2"] and len(link["record_ids"]) == 2


def test_zero_pct_becomes_unknown():
    owns, _ = clean_ownership(table(row("o", "a", "0", "0", "0")), "live", "2026-12-11", CleanStats())
    assert math.isnan(owns.iloc[0]["pct_low"]) and "zero_pct" in owns.iloc[0]["flags"]


def test_range_is_kept_and_flagged():
    owns, _ = clean_ownership(table(row("o", "a", "25–50%", "25", "50")), "live", "2026-12-11", CleanStats())
    assert owns.iloc[0]["pct_low"] == 25 and owns.iloc[0]["pct_high"] == 50
    assert "range_pct" in owns.iloc[0]["flags"]


def test_ambiguous_direction_goes_to_related():
    owns, related = clean_ownership(table(row("o", "a", role="parent; child")), "live", "2026-12-11", CleanStats())
    assert owns.empty and len(related) == 1


def test_future_start_date_flagged():
    owns, _ = clean_ownership(table(row("o", "a", start="2027-01-18")), "live", "2026-12-11", CleanStats())
    assert "future_start_date" in owns.iloc[0]["flags"]


def test_owners_over_100_beyond_rounding_are_conflicts():
    live = pd.DataFrame({"asset_id": ["a", "a", "b", "b"], "pct_low": [60.0, 50.0, 50.0, 50.5]})
    assert find_conflict_assets(live, CleanStats()) == {"a"}
