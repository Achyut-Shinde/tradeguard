"""The deal the officer enters, and the retrieval result built from it."""
from pydantic import BaseModel, Field, field_validator

from app.core.security import SAFE_ID
from app.schemas.verdict import Verdict


class Deal(BaseModel):
    deal_id: str = ""
    buyer: str = ""
    supplier_name: str
    supplier_country: str = ""          # ISO-2 code or common name ("ae", "UAE")
    supplier_identifier: str = ""       # optional registration number / LEI / IMO
    product: str = ""
    hs_code: str = ""
    amount: float | None = None
    currency: str = "USD"
    payment_type: str = ""

    @field_validator("deal_id")
    @classmethod
    def _safe_deal_id(cls, v: str) -> str:
        """deal_id names report files, so it must be a plain ID (no '/', no '..')."""
        if v and not SAFE_ID.match(v):
            raise ValueError("deal_id may only use letters, digits and _ . : -")
        return v

    def field_refs(self) -> dict[str, str]:
        """Stable field IDs (D-01...) so findings can cite the deal input."""
        names = ["buyer", "supplier_name", "supplier_country", "supplier_identifier", "product", "hs_code",
                 "amount", "payment_type"]
        return {f"D-{i:02d}": n for i, n in enumerate(names, start=1)}


class MatchCandidate(BaseModel):
    id: str
    name: str
    schema_: str = Field("", alias="schema")
    countries: list[str] = []
    is_sanctioned: bool = False
    confidence: float
    matched_on: str                     # name | alias | identifier
    matched_text: str = ""

    model_config = {"populate_by_name": True}


class ListingEvidence(BaseModel):
    listing_id: str
    entity_id: str
    authority: str
    kind: str
    regime: str
    program: str = ""
    reason: str = ""
    listing_date: str = ""
    source_url: str = ""


class LinkEvidence(BaseModel):
    owner_id: str
    asset_id: str
    pct_raw: str = ""
    start_date: str = ""
    sources: list[str] = []
    record_ids: list[str] = []
    flags: list[str] = []


class EntityBrief(BaseModel):
    id: str
    name: str
    schema_: str = Field("", alias="schema")
    countries: list[str] = []
    is_sanctioned: bool = False
    ofac_sdn: bool = False
    topics: list[str] = []
    source_url: str = ""

    model_config = {"populate_by_name": True}


class ScreeningResult(BaseModel):
    """Everything retrieval found for one deal: the facts the rules used and the evidence behind them."""
    deal: Deal
    candidates: list[MatchCandidate] = []
    matched: MatchCandidate | None = None
    verdict: Verdict | None = None
    entities: dict[str, EntityBrief] = {}
    listings: list[ListingEvidence] = []
    link_evidence: list[LinkEvidence] = []
    trade_alerts: list[str] = []
    suggested_links: list[dict] = []    # model-suggested, unreviewed (Phase 4)
    seconds: float = 0.0
