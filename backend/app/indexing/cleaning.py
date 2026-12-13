"""Phase 1 cleaning: turn the raw OpenSanctions CSVs into tidy tables ready for Neo4j.

The six cleaning rules (docs/TradeGuard_AI_Project_Report.md §7.4) are applied here, plus
two leftovers: drop entities with no link and no listing, and skip listings whose entity is missing.
Every rule records what it touched in CleanStats, so the build report can show the counts.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

AMBIGUOUS_ROLE = "parent; child"   # rule 5: direction unclear → RELATED_TO, not OWNS
OFAC_SDN_DATASET = "us_ofac_sdn"   # owners listed here seed the US 50% rule
OVER_100_TOLERANCE = 1.0           # rule 2: totals up to 101% are rounding noise, not conflicts


@dataclass
class CleanStats:
    counts: dict = field(default_factory=dict)

    def add(self, key: str, value: int) -> None:
        self.counts[key] = self.counts.get(key, 0) + int(value)


@dataclass
class CleanData:
    entities: pd.DataFrame
    owns: pd.DataFrame          # live + ended OWNS links (status column)
    related: pd.DataFrame       # ambiguous-direction links (RELATED_TO)
    listings: pd.DataFrame
    conflict_assets: set[str]   # assets whose known live owners add up to more than 100%
    stats: CleanStats


def split_multi(value: str) -> list[str]:
    """'a; b; c' → ['a', 'b', 'c'] ('' → [])."""
    return [part.strip() for part in value.split(";") if part.strip()] if value else []


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


# ── Entities ─────────────────────────────────────────────────────────────────

def clean_entities(nodes: pd.DataFrame, linked_ids: set[str], stats: CleanStats) -> pd.DataFrame:
    is_sanctioned = nodes["is_sanctioned"] == "True"
    orphan = ~nodes["id"].isin(linked_ids) & ~is_sanctioned
    stats.add("entities_dropped_orphan", orphan.sum())
    df = nodes[~orphan].copy()

    for col in ["aliases", "countries", "topics", "datasets", "program_ids", "identifiers"]:
        df[col] = df[col].map(split_multi)
    df["is_sanctioned"] = df["is_sanctioned"] == "True"
    df["target"] = df["target"] == "True"
    df["ofac_sdn"] = df["datasets"].map(lambda ds: OFAC_SDN_DATASET in ds)
    # One searchable string of every known name, for the fulltext index.
    df["names_text"] = [" | ".join([n, *a]) for n, a in zip(df["name"], df["aliases"])]
    stats.add("entities_kept", len(df))
    return df


# ── Ownership links ──────────────────────────────────────────────────────────

def _parse_pct(df: pd.DataFrame, stats: CleanStats, label: str) -> pd.DataFrame:
    df = df.copy()
    df["pct_low"] = pd.to_numeric(df["pct_low"], errors="coerce")
    df["pct_high"] = pd.to_numeric(df["pct_high"], errors="coerce")
    df["flags"] = [[] for _ in range(len(df))]

    unparsed = df["pct_low"].isna() & (df["percentage_raw"] != "")
    stats.add(f"{label}_pct_unparsed_to_unknown", unparsed.sum())
    for i in df.index[unparsed]:
        df.at[i, "flags"].append("unparsed_pct")

    zero = (df["pct_low"] == 0) & (df["pct_high"] == 0)               # rule 3
    stats.add(f"{label}_zero_pct_to_unknown", zero.sum())
    df.loc[zero, ["pct_low", "pct_high"]] = float("nan")
    for i in df.index[zero]:
        df.at[i, "flags"].append("zero_pct")

    ranged = df["pct_low"] < df["pct_high"]                          # rule 4 (kept as low/high)
    stats.add(f"{label}_range_pct", ranged.sum())
    for i in df.index[ranged]:
        df.at[i, "flags"].append("range_pct")
    return df


def _dedupe(df: pd.DataFrame, stats: CleanStats, label: str) -> pd.DataFrame:
    """Rule 1: one row per (owner, asset); keep the higher %, flag if sources disagree."""
    sizes = df.groupby(["owner_id", "asset_id"]).size()
    stats.add(f"{label}_duplicate_pairs", (sizes > 1).sum())
    stats.add(f"{label}_duplicate_rows", sizes[sizes > 1].sum())

    pair_size = df.groupby(["owner_id", "asset_id"])["owner_id"].transform("size")
    singles = df[pair_size == 1]
    single_rows = pd.DataFrame({
        "owner_id": singles["owner_id"],
        "asset_id": singles["asset_id"],
        "pct_low": singles["pct_low"],
        "pct_high": singles["pct_high"],
        "pct_raw": singles["percentage_raw"],
        "start_date": singles["start_date"],
        "end_date": singles["end_date"],
        "role": singles["role"],
        "sources": singles["source_datasets"].map(lambda v: sorted(set(split_multi(v)))),
        "record_ids": singles["ownership_record_id"].map(lambda r: [r]),
        "flags": singles["flags"].map(sorted),
    })

    rows = []
    for (owner, asset), group in df[pair_size > 1].groupby(["owner_id", "asset_id"], sort=False):
        first = group.iloc[0]
        flags = sorted({f for fl in group["flags"] for f in fl})
        if len(group) > 1:
            known = {(lo, hi) for lo, hi in zip(group["pct_low"], group["pct_high"]) if pd.notna(lo)}
            if len(known) > 1:
                flags.append("sources_disagree")
        starts = [d for d in group["start_date"] if d]
        ends = [d for d in group["end_date"] if d]
        rows.append({
            "owner_id": owner,
            "asset_id": asset,
            "pct_low": group["pct_low"].max(),
            "pct_high": group["pct_high"].max(),
            "pct_raw": " | ".join(sorted({r for r in group["percentage_raw"] if r})),
            "start_date": min(starts) if starts else "",
            "end_date": max(ends) if ends else "",
            "role": " | ".join(sorted({r for r in group["role"] if r})),
            "sources": sorted({s for v in group["source_datasets"] for s in split_multi(v)}),
            "record_ids": list(group["ownership_record_id"]),
            "flags": flags,
        })
    return pd.concat([single_rows, pd.DataFrame(rows, columns=single_rows.columns)], ignore_index=True)


def clean_ownership(raw: pd.DataFrame, status: str, snapshot_date: str, stats: CleanStats):
    """Returns (owns, related) for one ownership file. status is 'live' or 'ended'."""
    label = status
    stats.add(f"{label}_rows_raw", len(raw))
    raw = raw[raw["owner_id"] != raw["asset_id"]]                     # self-owning rows

    ambiguous = raw["role"].str.contains(AMBIGUOUS_ROLE, case=False, regex=False)   # rule 5
    stats.add(f"{label}_ambiguous_direction_to_related", ambiguous.sum())
    related = raw[ambiguous][["owner_id", "asset_id", "role", "source_datasets", "ownership_record_id"]].copy()
    related["status"] = status

    df = _parse_pct(raw[~ambiguous], stats, label)

    future = df["start_date"] > snapshot_date                         # rule 6
    stats.add(f"{label}_future_start_date", future.sum())
    for i in df.index[future]:
        df.at[i, "flags"].append("future_start_date")

    owns = _dedupe(df, stats, label)
    owns["status"] = status
    stats.add(f"{label}_links_kept", len(owns))
    return owns, related


def find_conflict_assets(live: pd.DataFrame, stats: CleanStats) -> set[str]:
    """Rule 2: assets whose known live owners add up to more than 100% (beyond rounding)."""
    totals = live.groupby("asset_id")["pct_low"].sum()
    conflict = set(totals[totals > 100 + OVER_100_TOLERANCE].index)
    stats.add("assets_owners_over_100", len(conflict))
    return conflict


# ── Listings ─────────────────────────────────────────────────────────────────

def _first_match(rules: list[dict], key: str, text: str) -> str:
    for rule in rules:
        if re.search(rule["pattern"], text, flags=re.IGNORECASE):
            return rule[key]
    return "unknown"


def clean_listings(sanctions: pd.DataFrame, entity_ids: set[str], authority_rules: dict,
                   stats: CleanStats) -> pd.DataFrame:
    missing = ~sanctions["entity_id"].isin(entity_ids)
    stats.add("listings_skipped_missing_entity", missing.sum())
    df = sanctions[~missing].copy()
    df["authorities"] = df["authority"].map(split_multi)
    df["kind"] = df["authority"].map(lambda a: _first_match(authority_rules["kinds"], "kind", a))
    df["regime"] = df["authority"].map(lambda a: _first_match(authority_rules["regimes"], "regime", a))
    stats.add("listings_kept", len(df))
    for kind, count in df["kind"].value_counts().items():
        stats.add(f"listings_kind_{kind}", count)
    return df


# ── Entry point ──────────────────────────────────────────────────────────────

def clean_all(data_dir: Path, config_dir: Path, snapshot_date: str) -> CleanData:
    stats = CleanStats()
    nodes = read_csv(data_dir / "nodes.csv")
    active = read_csv(data_dir / "ownership_active.csv")
    ended = read_csv(data_dir / "ownership_ended.csv")
    sanctions = read_csv(data_dir / "sanctions.csv")

    live_owns, live_related = clean_ownership(active, "live", snapshot_date, stats)
    ended_owns, ended_related = clean_ownership(ended, "ended", snapshot_date, stats)
    for frame in (live_owns, ended_owns):
        frame["flags"] = frame["flags"].map(list)

    conflict = find_conflict_assets(live_owns, stats)
    for i in live_owns.index[live_owns["asset_id"].isin(conflict)]:
        live_owns.at[i, "flags"] = [*live_owns.at[i, "flags"], "owners_over_100"]

    linked = set(pd.concat([active["owner_id"], active["asset_id"], ended["owner_id"], ended["asset_id"]]))
    entities = clean_entities(nodes, linked, stats)
    rules = json.loads((config_dir / "authorities.json").read_text(encoding="utf-8"))
    listings = clean_listings(sanctions, set(entities["id"]), rules, stats)

    return CleanData(
        entities=entities,
        owns=pd.concat([live_owns, ended_owns], ignore_index=True),
        related=pd.concat([live_related, ended_related], ignore_index=True),
        listings=listings,
        conflict_assets=conflict,
        stats=stats,
    )
