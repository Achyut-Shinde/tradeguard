"""Findings drafted for the officer, the critic's review, and the officer's decision."""
from typing import Literal

from pydantic import BaseModel, Field

Topic = Literal["direct_list_match", "ownership_and_control", "other_regimes", "country_exposure", "data_gaps",
                "ownership_history", "past_case_patterns", "product_risk"]


class Finding(BaseModel):
    id: str = Field(description="F1, F2, ...")
    topic: Topic
    type: Literal["risk_flag", "mitigating_factor"]
    title: str
    explanation: str
    evidence_ids: list[str] = Field(description="IDs copied from the input only")
    materiality: Literal["High", "Medium", "Low"]


class ReportNarrative(BaseModel):
    """The descriptive part of the PDF report, written for a compliance officer.

    Newer sections default to "" so older saved reports still load; the PDF fills any empty
    section with fixed wording from `app/exports/writeup.py`."""
    executive_summary: str = Field(description="Two paragraphs (120-180 words): who the supplier is, the verdict "
                                               "and score, the main reasons, and what the bank should do")
    supplier_profile: str = Field("", description="One paragraph (70-120 words): the supplier as entered, the "
                                                  "matched record, match confidence, countries, own listings")
    verdict_rationale: str = Field("", description="One paragraph (90-150 words): how the rules reached the "
                                                   "verdict, the blocked share against the 50% threshold")
    ownership_explanation: str = Field(description="Walk through the ownership level by level (120-250 words), "
                                                   "naming owners and quoting shares exactly")
    sanctions_exposure: str = Field("", description="One paragraph (70-140 words): which authorities and "
                                                    "programmes list the supplier or its owners, and why it matters")
    risk_assessment: str = Field("", description="One paragraph (80-140 words): the overall risk picture")
    risk_drivers: list[str] = Field(description="Main reasons for concern, one sentence each")
    mitigating_points: list[str] = Field(description="Facts that lower the concern (may be empty)")
    recommended_actions: list[str] = Field(description="Concrete next steps for the officer")
    data_limitations: list[str] = Field(description="Gaps or caveats in the data behind this result")
    conclusion: str = Field("", description="One closing paragraph (50-90 words): result, required action, "
                                            "and that the officer makes the final call")


class FindingSet(BaseModel):
    findings: list[Finding]
    open_questions: list[str] = Field(default_factory=list, description="Questions to ask the supplier")
    summary: str = Field(description="One paragraph for the officer")
    narrative: ReportNarrative | None = Field(None, description="Descriptive report text (always fill it)")


class Critique(BaseModel):
    issues: list[str]
    revision_instructions: list[str]


class OfficerDecision(BaseModel):
    action: Literal["approve", "override"]
    final_verdict: Literal["BLOCKED", "REVIEW", "CLEAR"] | None = None   # required when overriding
    reason: str = ""
    officer: str = "officer"
