"""Risk score 0–100 from fixed bands: BLOCKED 90–100, REVIEW 40–89, CLEAR 0–39."""


def blocked_score(share: float, direct_listing: bool) -> int:
    """Direct listing = 100; otherwise 90 + 1 point per 10% blocked share (55% → 96)."""
    if direct_listing:
        return 100
    return min(100, int(90 + min(share, 100.0) / 10 + 0.5))


def review_score(possible_share: float, extra_alerts: int = 0) -> int:
    """40 + up to 49 points for the share that might be blocked, +3 per extra alert."""
    return min(89, int(40 + 0.49 * min(possible_share, 100.0) + 0.5) + 3 * extra_alerts)


def clear_score(alerts: int) -> int:
    """5 points per minor alert (risk tags, sold stakes held by listed owners), capped at 39."""
    return min(39, 5 * alerts)
