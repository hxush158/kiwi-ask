"""FastAPI app: `uv run uvicorn kiwi_ask.app.main:app`."""

import json
import logging
import time
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from openai import OpenAI, OpenAIError

from kiwi_ask.answer import AskOutcome, SearchFn, answer_question
from kiwi_ask.app.schemas import AskRequest, AskResponse, CitationOut
from kiwi_ask.common.config import Settings, get_settings
from kiwi_ask.common.llm import get_chat_client

logger = logging.getLogger("kiwi_ask.request")
logging.basicConfig(level=logging.INFO)

app = FastAPI(title="KiwiAsk", version="0.1.0")


def get_search() -> SearchFn:
    raise NotImplementedError("wired after T3 merges")


@lru_cache(maxsize=1)
def get_chat() -> OpenAI:
    """One client (and credential) per process, created on first /ask."""
    return get_chat_client()


def _log(
    request: AskRequest, outcome: AskOutcome | None, started: float, **extra: object
) -> None:
    # Counts, timings and token usage only: never the question, chunks or answer.
    record: dict[str, object] = {
        "agency": request.agency,
        "total_ms": round((time.perf_counter() - started) * 1000, 1),
    }
    if outcome is not None:
        record |= {
            "answered": outcome.answered,
            "chunks": outcome.chunks_retrieved,
            "citations": len(outcome.citations),
            "citations_dropped": outcome.citations_dropped,
            "timings_ms": outcome.timings_ms,
            "usage": outcome.usage,
            "failure": outcome.failure,
        }
    record |= extra
    logger.info(json.dumps(record, ensure_ascii=False))


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/ask")
def ask(
    request: AskRequest,
    search: Annotated[SearchFn, Depends(get_search)],
    client: Annotated[OpenAI, Depends(get_chat)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AskResponse:
    started = time.perf_counter()
    try:
        outcome = answer_question(
            question=request.question,
            agency=request.agency,
            search=search,
            client=client,
            deployment=settings.chat_deployment,
            min_reranker_score=settings.min_reranker_score,
        )
    except OpenAIError as exc:
        _log(request, None, started, answered=False, failure=type(exc).__name__)
        raise HTTPException(status_code=502, detail="Model call failed.") from exc

    _log(request, outcome, started)
    return AskResponse(
        answered=outcome.answered,
        answer=outcome.answer,
        citations=[
            CitationOut(
                title=c.chunk.title,
                agency=c.chunk.agency,
                url=c.chunk.url,
                section=c.chunk.section,
                quote=c.quote,
            )
            for c in outcome.citations
        ],
        notices=outcome.notices,
        timings_ms=outcome.timings_ms,
        usage=outcome.usage,
    )
