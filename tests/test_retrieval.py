"""Retrieval tests with fake model and search clients: no Azure calls."""

from types import SimpleNamespace
from typing import Any, cast

import pytest
from azure.search.documents import SearchClient
from openai import OpenAI

from kiwi_ask import retrieval
from kiwi_ask.common.config import Settings
from kiwi_ask.models import RetrievedChunk

SETTINGS = Settings(
    azure_openai_endpoint="https://example.openai.azure.com",
    chat_deployment="chat-test",
    embed_deployment="embed-test",
    search_endpoint="https://example.search.windows.net",
    search_index="kiwiask-test",
    docintel_endpoint=None,
    min_reranker_score=1.5,
)

EN_QUESTION = "Can my landlord raise the rent after 8 months?"
ZH_QUESTION = "房东 8 个月后可以涨租金吗？"
REWRITE = "rent increase 12 months landlord"


def make_hit(chunk_id: str, score: float | None) -> dict[str, Any]:
    return {
        "id": chunk_id,
        "doc_file": "rent-increases.pdf",
        "agency": "tenancy",
        "title": "Rent increases",
        "section": "Rent increases > Notice",
        "content": "Rent can only be increased once every 12 months.",
        "url": "https://www.tenancy.govt.nz/rent-bond-and-bills/changes-to-rent/",
        "licence": "Crown copyright",
        "retrieved": "2026-11-20",
        "page": 1,
        "@search.score": 0.03,
        "@search.reranker_score": score,
    }


class FakeLLM:
    """Records chat and embedding calls; mimics the openai client shape."""

    def __init__(self, rewrite: str = REWRITE) -> None:
        self.chat_calls: list[dict[str, Any]] = []
        self.embed_calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._chat(rewrite))
        )
        self.embeddings = SimpleNamespace(create=self._embed)

    def _chat(self, rewrite: str):
        def create(**kwargs: Any) -> Any:
            self.chat_calls.append(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=rewrite),
                        finish_reason="stop",
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=80, completion_tokens=120),
            )

        return create

    def _embed(self, **kwargs: Any) -> Any:
        self.embed_calls.append(kwargs)
        return SimpleNamespace(data=[SimpleNamespace(embedding=[0.1, 0.2, 0.3])])


class FakeSearchClient:
    def __init__(self, hits: list[dict[str, Any]] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.hits = hits if hits is not None else [make_hit("rent-0", 2.7)]

    def search(self, **kwargs: Any) -> list[dict[str, Any]]:
        self.calls.append(kwargs)
        return self.hits


def run(
    question: str, agency: Any = None, top: int = 5, **fakes: Any
) -> tuple[retrieval.SearchResult, FakeLLM, FakeSearchClient]:
    llm = fakes.get("llm", FakeLLM())
    search_client = fakes.get("search_client", FakeSearchClient())
    result = retrieval.search_detailed(
        question,
        agency,
        top,
        llm=cast(OpenAI, llm),
        search_client=cast(SearchClient, search_client),
        settings=SETTINGS,
    )
    return result, llm, search_client


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (EN_QUESTION, False),
        ("Is the pet bond refundable? $200", False),
        (ZH_QUESTION, True),
        ("pet bond 可以退吗", True),
    ],
)
def test_needs_rewrite(text: str, expected: bool) -> None:
    assert retrieval.needs_rewrite(text) is expected


def test_english_question_skips_rewrite() -> None:
    _, llm, search_client = run(EN_QUESTION)

    assert llm.chat_calls == []
    assert search_client.calls[0]["search_text"] == EN_QUESTION
    assert llm.embed_calls == [{"model": "embed-test", "input": EN_QUESTION}]


def test_skipped_rewrite_reports_zero_usage_and_both_timings() -> None:
    result, _, _ = run(EN_QUESTION)

    assert result.usage == {"prompt_tokens": 0, "completion_tokens": 0}
    assert set(result.timings_ms) == {"rewrite", "search"}
    assert result.timings_ms["rewrite"] == 0
    assert result.timings_ms["search"] >= 0
    assert result.rewritten_query is None


def test_chinese_question_is_rewritten_once_and_vector_uses_original() -> None:
    result, llm, search_client = run(ZH_QUESTION)

    assert len(llm.chat_calls) == 1
    chat_call = llm.chat_calls[0]
    assert chat_call["model"] == "chat-test"
    assert chat_call["reasoning_effort"] == "low"
    assert chat_call["messages"][-1] == {"role": "user", "content": ZH_QUESTION}

    assert search_client.calls[0]["search_text"] == REWRITE
    assert llm.embed_calls == [{"model": "embed-test", "input": ZH_QUESTION}]
    assert result.usage == {"prompt_tokens": 80, "completion_tokens": 120}
    assert result.rewritten_query == REWRITE


def test_empty_rewrite_falls_back_to_original_question() -> None:
    result, _, search_client = run(ZH_QUESTION, llm=FakeLLM(rewrite="  "))

    assert search_client.calls[0]["search_text"] == ZH_QUESTION
    assert result.rewritten_query == ZH_QUESTION


def test_hybrid_semantic_query_shape() -> None:
    _, _, search_client = run(EN_QUESTION, top=3)

    call = search_client.calls[0]
    assert len(search_client.calls) == 1
    (vector_query,) = call["vector_queries"]
    assert vector_query.vector == [0.1, 0.2, 0.3]
    assert vector_query.k_nearest_neighbors == 50
    assert vector_query.fields == "content_vector"
    assert call["query_type"] == "semantic"
    assert call["semantic_configuration_name"] == "default"
    assert call["top"] == 3
    assert call["filter"] is None
    assert "content_vector" not in call["select"]


def test_agency_filter_is_passed_through() -> None:
    _, _, search_client = run(EN_QUESTION, agency="nhc")

    assert search_client.calls[0]["filter"] == "agency eq 'nhc'"


def test_invalid_agency_raises_before_any_call() -> None:
    llm, search_client = FakeLLM(), FakeSearchClient()

    with pytest.raises(ValueError, match="acc"):
        run(EN_QUESTION, agency="acc", llm=llm, search_client=search_client)

    assert llm.chat_calls == [] and llm.embed_calls == []
    assert search_client.calls == []


def test_hits_map_to_retrieved_chunks_with_reranker_score() -> None:
    hits = [make_hit("rent-0", 2.7), make_hit("rent-1", None)]
    llm, search_client = FakeLLM(), FakeSearchClient(hits)

    chunks = retrieval.search(
        EN_QUESTION,
        llm=cast(OpenAI, llm),
        search_client=cast(SearchClient, search_client),
        settings=SETTINGS,
    )

    assert all(isinstance(chunk, RetrievedChunk) for chunk in chunks)
    assert [chunk.id for chunk in chunks] == ["rent-0", "rent-1"]
    assert chunks[0].reranker_score == 2.7
    assert chunks[0].section == "Rent increases > Notice"
    assert chunks[1].reranker_score is None
