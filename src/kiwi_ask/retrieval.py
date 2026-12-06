"""Hybrid + semantic retrieval over the `kiwiask-m1` index (M1 spec: Retrieval, D5, D6).

Read only: this module never creates, changes or deletes the index or its documents.

Run against the real index:

    uv run python -m kiwi_ask.retrieval "Can my landlord raise the rent after 8 months?"
"""

import argparse
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, get_args

from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizedQuery
from openai import OpenAI

from kiwi_ask.common.azure import get_search_client
from kiwi_ask.common.config import Settings, get_settings
from kiwi_ask.common.llm import get_chat_client
from kiwi_ask.models import Agency, RetrievedChunk

logger = logging.getLogger(__name__)

VECTOR_FIELD = "content_vector"
VECTOR_CANDIDATES = 50
SEMANTIC_CONFIGURATION = "default"
# gpt-5-mini counts reasoning tokens against this cap, so it must leave room for
# reasoning as well as the few words of the query itself.
REWRITE_MAX_COMPLETION_TOKENS = 400

# Every index field except the vector: no need to download 1536 floats per hit.
SELECT_FIELDS = [
    name for name in RetrievedChunk.model_fields if name != "reranker_score"
]

# CJK ideographs, CJK punctuation, kana, hangul and full-width forms.
_NON_ENGLISH = re.compile(
    r"[　-〿぀-ヿ㐀-䶿一-鿿"
    r"가-힯豈-﫿＀-￯]"
)

REWRITE_PROMPT = (
    "You turn a user's question about New Zealand tenancy or natural hazard "
    "insurance into a short English search query (3-10 words) for searching "
    "official English guidance. Keep key terms such as 'rent increase', "
    "'bond', 'Natural Hazards Commission'. Reply with the query only: no "
    "quotes, no explanation. Do not answer the question."
)


@dataclass(frozen=True)
class SearchResult:
    """Retrieval output plus what T4 reports in `/ask` (timings and token usage)."""

    chunks: list[RetrievedChunk]
    # "rewrite": query rewrite (0 when skipped); "search": embedding + search call.
    timings_ms: dict[str, float]
    # prompt_tokens / completion_tokens of the rewrite call (0 when skipped).
    usage: dict[str, int]
    # Keyword text the rewrite step produced (None when skipped). Falls back to
    # the original question if the model returned nothing. For the CLI and
    # debugging only: it is user-derived text, so it is never logged.
    rewritten_query: str | None = None


def needs_rewrite(text: str) -> bool:
    """Cheap "not English" check: any CJK character means rewrite."""
    return _NON_ENGLISH.search(text) is not None


def validate_agency(agency: str | None) -> Agency | None:
    if agency is None:
        return None
    if agency not in get_args(Agency):
        raise ValueError(
            f"Unknown agency {agency!r}; expected one of {get_args(Agency)}."
        )
    return agency  # type: ignore[return-value]  # narrowed by the check above


def rewrite_query(
    question: str, *, llm: OpenAI, deployment: str
) -> tuple[str, dict[str, int]]:
    """Ask the chat model for an English search query. Returns (query, usage)."""
    response = llm.chat.completions.create(
        model=deployment,
        messages=[
            {"role": "system", "content": REWRITE_PROMPT},
            {"role": "user", "content": question},
        ],
        reasoning_effort="low",
        max_completion_tokens=REWRITE_MAX_COMPLETION_TOKENS,
    )
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    if response.usage is not None:
        usage = {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
        }
    text = (response.choices[0].message.content or "").strip().strip("\"'")
    if not text:
        # Reasoning used up the cap or the model returned nothing: keyword search
        # on the original question is still better than no search.
        logger.warning(
            "rewrite returned no text (finish_reason=%s); using original question",
            response.choices[0].finish_reason,
        )
        return question, usage
    return text, usage


def embed(text: str, *, llm: OpenAI, deployment: str) -> list[float]:
    response = llm.embeddings.create(model=deployment, input=text)
    return response.data[0].embedding


def _to_chunk(hit: dict[str, Any]) -> RetrievedChunk:
    fields = {name: hit[name] for name in SELECT_FIELDS}
    return RetrievedChunk(**fields, reranker_score=hit.get("@search.reranker_score"))


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def search_detailed(
    query: str,
    agency: Agency | None = None,
    top: int = 5,
    *,
    llm: OpenAI | None = None,
    search_client: SearchClient | None = None,
    settings: Settings | None = None,
) -> SearchResult:
    """Rewrite (if not English), embed the original question, run one hybrid query."""
    agency = validate_agency(agency)
    settings = settings or get_settings()
    llm = llm or get_chat_client()
    search_client = search_client or get_search_client()

    keyword_text = query
    rewrite_ms = 0.0
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    rewritten = needs_rewrite(query)
    if rewritten:
        start = time.perf_counter()
        keyword_text, usage = rewrite_query(
            query, llm=llm, deployment=settings.chat_deployment
        )
        rewrite_ms = _elapsed_ms(start)

    start = time.perf_counter()
    # D6: vectors work cross-lingually, so embed the original question.
    vector = embed(query, llm=llm, deployment=settings.embed_deployment)
    hits = search_client.search(
        search_text=keyword_text,
        vector_queries=[
            VectorizedQuery(
                vector=vector,
                k_nearest_neighbors=VECTOR_CANDIDATES,
                fields=VECTOR_FIELD,
            )
        ],
        query_type="semantic",
        semantic_configuration_name=SEMANTIC_CONFIGURATION,
        filter=f"agency eq '{agency}'" if agency else None,
        select=SELECT_FIELDS,
        top=top,
    )
    chunks = [_to_chunk(hit) for hit in hits]
    search_ms = _elapsed_ms(start)

    timings = {"rewrite": rewrite_ms, "search": search_ms}
    # No question text or chunk content in logs.
    logger.info(
        "retrieval rewrite=%s agency=%s results=%d timings_ms=%s usage=%s",
        rewritten,
        agency,
        len(chunks),
        timings,
        usage,
    )
    return SearchResult(
        chunks=chunks,
        timings_ms=timings,
        usage=usage,
        rewritten_query=keyword_text if rewritten else None,
    )


def search(
    query: str,
    agency: Agency | None = None,
    top: int = 5,
    *,
    llm: OpenAI | None = None,
    search_client: SearchClient | None = None,
    settings: Settings | None = None,
) -> list[RetrievedChunk]:
    """Spec interface: the best chunks for a question in English or Chinese."""
    return search_detailed(
        query, agency, top, llm=llm, search_client=search_client, settings=settings
    ).chunks


def main() -> None:
    parser = argparse.ArgumentParser(description="Search the KiwiAsk M1 index.")
    parser.add_argument("question")
    parser.add_argument("--agency", choices=get_args(Agency))
    parser.add_argument("--top", type=int, default=5)
    args = parser.parse_args()

    result = search_detailed(args.question, args.agency, args.top)
    print(f"rewritten_query={result.rewritten_query!r}")
    print(f"timings_ms={result.timings_ms} usage={result.usage}")
    for chunk in result.chunks:
        print(f"{chunk.id} | {chunk.section} | reranker_score={chunk.reranker_score}")


if __name__ == "__main__":
    main()
