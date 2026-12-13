"""Past-case lessons (risk patterns) and model-suggested graph links."""
from typing import Literal

from pydantic import BaseModel, Field

# Fixed vocabulary shared by verdict reason codes and pattern signals, so lessons can be matched to deals.
Signal = Literal[
    "direct_listing", "ofac_50_rule", "multi_level_chain", "share_unknown", "owners_over_100", "other_regime_50",
    "minority_sanctioned_owner", "ambiguous_name", "weak_name_match", "past_sanctioned_owner", "risk_tags",
    "trade_alert", "no_sanctioned_owner", "possible_match", "no_record",
]


class ExtractedPattern(BaseModel):
    """What the LLM returns for one lesson in a memo."""
    title: str = Field(description="Short name of the lesson, max 10 words")
    lesson: str = Field(description="The reusable rule of thumb, one or two sentences")
    signals: list[Signal] = Field(description="Which situations this lesson applies to")
    recommended_action: Literal["clear", "escalate", "block"]
    evidence_quote: str = Field(description="Exact sentence copied from the memo that supports the lesson")


class ExtractedPatternSet(BaseModel):
    patterns: list[ExtractedPattern]


class RiskPattern(ExtractedPattern):
    id: str
    case_id: str
    status: Literal["silver", "gold"] = "silver"     # silver = unapproved, gold = officer-approved
    extracted_by: str = ""


class SuggestedLink(BaseModel):
    """One link an LLM read in an entity's description."""
    relation: Literal["OWNED_BY", "SUBSIDIARY_OF", "CONTROLLED_BY", "OPERATED_BY", "SUPPLIES", "ASSOCIATED_WITH"]
    object_name: str = Field(description="Name of the other party exactly as written in the text")
    quote: str = Field(description="Exact words from the text that state this link")


class SuggestedLinkSet(BaseModel):
    links: list[SuggestedLink]
