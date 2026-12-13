"""Data shapes for the rules engine's output."""
from typing import Literal

from pydantic import BaseModel, Field

VerdictLabel = Literal["BLOCKED", "REVIEW", "CLEAR"]


class ChainLink(BaseModel):
    """One ownership link that counts towards the blocked share."""
    owner_id: str
    asset_id: str
    pct_low: float | None
    pct_high: float | None
    owner_status: str            # LISTED | BLOCKED | REVIEW (status of the owner under the 50% rule)


class Reason(BaseModel):
    code: str                    # e.g. direct_listing, ofac_50_rule, share_unknown
    text: str


class Verdict(BaseModel):
    supplier_id: str
    verdict: VerdictLabel
    risk_score: int = Field(ge=0, le=100)
    reasons: list[Reason]
    blocked_share_low: float = 0.0     # OFAC-blocked share we are sure of
    blocked_share_high: float = 0.0    # if every unknown/ranged share were at its maximum
    chain: list[ChainLink] = []
    unknown_share_links: int = 0
    ended_links_ignored: int = 0
    trade_alerts: list[str] = []
    data_snapshot: str = ""
