"""Fake search and chat client shared by the answer and API tests (no Azure)."""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, cast

from openai import OpenAI

from kiwi_ask.answer import Answer
from kiwi_ask.models import Agency, RetrievedChunk


def make_chunk(
    id: str,
    content: str,
    agency: Agency = "tenancy",
    score: float | None = 3.0,
) -> RetrievedChunk:
    return RetrievedChunk(
        id=id,
        doc_file=f"{id}.pdf",
        agency=agency,
        title=f"Title {id}",
        section=f"Section {id}",
        content=content,
        url=f"https://example.govt.nz/{id}",
        licence="test",
        retrieved="2026-11-30",
        page=1,
        reranker_score=score,
    )


@dataclass
class FakeSearchResult:
    chunks: list[RetrievedChunk]
    timings_ms: dict[str, float] = field(
        default_factory=lambda: {"rewrite": 12.0, "search": 34.0}
    )
    usage: dict[str, int] = field(
        default_factory=lambda: {"prompt_tokens": 50, "completion_tokens": 8}
    )


class FakeSearch:
    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self.chunks = chunks
        self.calls: list[tuple[str, Agency | None]] = []

    def __call__(self, query: str, agency: Agency | None) -> FakeSearchResult:
        self.calls.append((query, agency))
        return FakeSearchResult(chunks=self.chunks)


class FakeChat:
    """Mimics `client.chat.completions.parse` and records every call."""

    def __init__(self, answer: Answer | None) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        message = SimpleNamespace(parsed=self.answer, refusal=None)
        usage = SimpleNamespace(
            prompt_tokens=900,
            completion_tokens=200,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=120),
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)

    def as_client(self) -> OpenAI:
        return cast(OpenAI, self)
