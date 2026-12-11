"""Request and response models for the KiwiAsk API (M1 spec, API section)."""

from pydantic import BaseModel, Field

from kiwi_ask.models import Agency


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    agency: Agency | None = None


class CitationOut(BaseModel):
    title: str
    agency: Agency
    url: str
    section: str
    quote: str


class AskResponse(BaseModel):
    answered: bool
    answer: str
    citations: list[CitationOut]
    notices: list[str]
    timings_ms: dict[str, float]  # "rewrite", "search", "answer"
    usage: dict[str, dict[str, int]]  # per step: "rewrite", "answer"
