"""
The profile's sections. To extend the profile, add a SectionSpec to CLAIM_SECTIONS; the writer's output schema,
prompt and validator pick it up automatically.
"""

from dataclasses import dataclass

from pydantic import BaseModel, Field, create_model


@dataclass(frozen=True)
class SectionSpec:
    name: str
    title: str
    guidance: str


CLAIM_SECTIONS: list[SectionSpec] = [
    SectionSpec(
        "style",
        "Style",
        "How they invest: funds vs single stocks, factor or regional tilts, how often and how regularly they invest.",
    ),
    SectionSpec(
        "risk",
        "Risk",
        "Concentration, shorting or leverage, defensive holdings, how much risk they take with position sizes.",
    ),
    SectionSpec(
        "behavior",
        "Behavior",
        "Patterns in their decisions: rebalancing, averaging down, reacting to earnings or news, holding periods.",
    ),
]


class Claim(BaseModel):
    text: str = Field(description="One plain-English sentence about the investor")
    evidence: list[str] = Field(description="Evidence ids (e.g. E3) that support the claim; at least one")


class ResearchInterests(BaseModel):
    """Topics to look for in research. No individual tickers or company names."""

    themes: list[str] = Field(description="Investment themes and styles, e.g. value investing, dividend income")
    macro: list[str] = Field(description="Macro topics and events, e.g. inflation, interest rates, Fed policy")
    industries: list[str] = Field(description="Industries and sectors, e.g. semiconductors, utilities")
    regions: list[str] = Field(description="Countries and regions, e.g. Japan, emerging markets")


def profile_model() -> type[BaseModel]:
    """The writer's output schema, built from the section list."""
    fields: dict = {"summary": (str, Field(description="Two or three sentences describing the investor"))}
    for spec in CLAIM_SECTIONS:
        fields[spec.name] = (list[Claim], Field(description=spec.guidance, max_length=5))
    fields["research_interests"] = (ResearchInterests, ...)
    return create_model("InvestorProfile", **fields)
