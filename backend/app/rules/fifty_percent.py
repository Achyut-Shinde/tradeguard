"""The OFAC 50% rule, in plain Python (no LLM, no database).

Idea: start from listed parties ("seeds"). In each round, look at every company they (or
companies already blocked) own, and ADD UP the shares held by blocked owners:

    known share ≥ 50%                          → BLOCKED
    could reach 50% if unknown/ranged shares    → REVIEW   (share unknown or range crosses 50)
      were at their maximum, or totals > 100%
    some blocked owner, but clearly < 50%       → LINKED   (minority stake)

A blocked owner's whole stake counts: 25% held by a blocked company is 25%, never 25% × 60%.
Round k reaches companies k ownership steps below a seed, so `max_depth` rounds = "up to k levels".
Sets only grow, so ownership loops cannot run forever.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

THRESHOLD = 50.0
LISTED, BLOCKED, REVIEW, LINKED = "LISTED", "BLOCKED", "REVIEW", "LINKED"


@dataclass(frozen=True)
class Link:
    """One live ownership link: `owner` owns pct_low..pct_high % of `asset` (None = unknown)."""
    owner: str
    asset: str
    pct_low: float | None
    pct_high: float | None


@dataclass
class Status:
    status: str                      # LISTED | BLOCKED | REVIEW | LINKED
    level: int                       # ownership steps below a seed (0 = the seed itself)
    share_low: float = 0.0           # blocked share we are sure of
    share_high: float = 0.0          # blocked share if every unknown/ranged share were at its max
    owners: list[Link] = field(default_factory=list)   # links from blocked/review owners that count
    conflict: bool = False           # owners add up to more than 100%


def index_by_owner(links: Iterable[Link]) -> dict[str, list[Link]]:
    by_owner: dict[str, list[Link]] = defaultdict(list)
    for link in links:
        if link.owner != link.asset:
            by_owner[link.owner].append(link)
    return by_owner


def _assess(asset: str, incoming: list[Link], blocked: dict[str, Status], review: dict[str, Status],
            level: int, conflict_assets: set[str]) -> Status | None:
    """Status of one asset given the current blocked/review owners (None = untouched)."""
    sure, maybe, counted = 0.0, 0.0, []
    for link in incoming:
        if link.owner in blocked:
            sure += link.pct_low or 0.0
            maybe += link.pct_high if link.pct_high is not None else 100.0
            counted.append(link)
        elif link.owner in review:   # owner might be blocked: its stake could count in full
            maybe += link.pct_high if link.pct_high is not None else 100.0
            counted.append(link)
    if not counted:
        return None
    sure, maybe = min(sure, 100.0), min(maybe, 100.0)
    conflict = asset in conflict_assets
    if sure >= THRESHOLD and not conflict:
        status = BLOCKED
    elif maybe >= THRESHOLD or (sure >= THRESHOLD and conflict):
        status = REVIEW
    else:
        status = LINKED
    return Status(status, level, sure, maybe, counted, conflict)


def propagate(links: Iterable[Link], seeds: Iterable[str], max_depth: int = 3,
              conflict_assets: set[str] | None = None) -> dict[str, Status]:
    """Apply the 50% rule from `seeds` through live `links`, up to `max_depth` ownership steps."""
    conflict_assets = conflict_assets or set()
    by_owner = index_by_owner(links)
    by_asset: dict[str, list[Link]] = defaultdict(list)
    for owner_links in by_owner.values():
        for link in owner_links:
            by_asset[link.asset].append(link)

    blocked = {seed: Status(LISTED, 0, 100.0, 100.0) for seed in seeds}
    review: dict[str, Status] = {}
    linked: dict[str, Status] = {}

    for level in range(1, max_depth + 1):
        # Only assets owned by someone blocked or under review can change this round.
        candidates = {link.asset for owner in (*blocked, *review) for link in by_owner.get(owner, ())}
        changed = False
        new_blocked, new_review, new_linked = {}, {}, {}
        for asset in candidates:
            if asset in blocked:
                continue
            result = _assess(asset, by_asset[asset], blocked, review, level, conflict_assets)
            if result is None:
                continue
            previous = review.get(asset) or linked.get(asset)
            if previous and previous.status == result.status and previous.share_high == result.share_high:
                continue
            if previous:   # keep the level where it was first reached
                result.level = previous.level
            {BLOCKED: new_blocked, REVIEW: new_review, LINKED: new_linked}[result.status][asset] = result
            changed = True
        if not changed:
            break
        blocked.update(new_blocked)
        for asset in new_blocked:
            review.pop(asset, None)
            linked.pop(asset, None)
        review.update(new_review)
        for asset in new_review:
            linked.pop(asset, None)
        linked.update(new_linked)

    return {**linked, **review, **blocked}
