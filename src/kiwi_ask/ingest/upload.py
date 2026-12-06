"""Upload chunks with merge-or-upload and delete chunks that no longer exist."""

import logging
import re
import time
from typing import Any, Protocol

from kiwi_ask.ingest.sources import Source

log = logging.getLogger(__name__)

BATCH_SIZE = 100  # each document carries a 1536-float vector (~30 KB of JSON)

_KEY_CHARS = re.compile(r"^[A-Za-z0-9_\-=]+$")  # allowed in an AI Search document key


class DocumentStore(Protocol):
    """The two `SearchClient` methods ingestion uses (a fake in tests)."""

    def merge_or_upload_documents(
        self, documents: list[dict[str, Any]], **kwargs: Any
    ) -> list[Any]: ...

    def delete_documents(
        self, documents: list[dict[str, Any]], **kwargs: Any
    ) -> list[Any]: ...


def chunk_id(stem: str, index: int) -> str:
    """`<file stem>-<chunk index>` (spec). Stable as long as the chunker output is."""
    key = f"{stem}-{index}"
    if not _KEY_CHARS.match(key):
        raise ValueError(f"{key!r} is not a valid search document key")
    return key


def index_document(
    source: Source,
    key: str,
    section: str,
    content: str,
    page: int,
    vector: list[float],
) -> dict[str, Any]:
    return {
        "id": key,
        "doc_file": source.file,
        "agency": source.agency,
        "title": source.title,
        "section": section,
        "content": content,
        "content_vector": vector,
        "url": source.url,
        "licence": source.licence,
        "retrieved": source.retrieved,
        "page": page,
    }


def _failures(results: list[Any]) -> list[str]:
    return [f"{r.key}: {r.error_message}" for r in results if not r.succeeded]


def upload(store: DocumentStore, documents: list[dict[str, Any]]) -> list[str]:
    """Merge-or-upload in batches. Returns one message per failed document."""
    failures: list[str] = []
    for start in range(0, len(documents), BATCH_SIZE):
        batch = documents[start : start + BATCH_SIZE]
        began = time.perf_counter()
        failures += _failures(store.merge_or_upload_documents(documents=batch))
        log.info("uploaded %d chunks in %.2fs", len(batch), time.perf_counter() - began)
    return failures


def delete(store: DocumentStore, ids: list[str]) -> list[str]:
    """Delete chunks by id. Returns one message per failed id."""
    failures: list[str] = []
    for start in range(0, len(ids), BATCH_SIZE):
        batch = [{"id": i} for i in ids[start : start + BATCH_SIZE]]
        failures += _failures(store.delete_documents(documents=batch))
    return failures
