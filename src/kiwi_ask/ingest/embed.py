"""Embed chunks with the `EMBED_DEPLOYMENT` deployment (Azure v1 endpoint, keyless)."""

import logging
import time
from typing import Protocol

from openai import OpenAI

from kiwi_ask.common.config import get_settings
from kiwi_ask.common.llm import get_chat_client
from kiwi_ask.ingest.index import VECTOR_DIMENSIONS

log = logging.getLogger(__name__)

BATCH_SIZE = 16  # ~16 x 650 tokens per request keeps each call well under TPM limits


class Embedder(Protocol):
    tokens: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def embed_text(title: str, section: str, content: str) -> str:
    """Spec step 4: title + heading path + chunk text."""
    header = f"{title}\n{section}" if section else title
    return f"{header}\n\n{content}"


class AzureEmbedder:
    def __init__(self, client: OpenAI, deployment: str, batch_size: int = BATCH_SIZE):
        self._client = client
        self._deployment = deployment
        self._batch_size = batch_size
        self.tokens = 0
        self.seconds = 0.0

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            began = time.perf_counter()
            response = self._client.embeddings.create(
                model=self._deployment, input=batch
            )
            elapsed = time.perf_counter() - began
            by_index = {item.index: item.embedding for item in response.data}
            if by_index.keys() != set(range(len(batch))):
                raise RuntimeError("Embedding response does not match the input batch.")
            for i in range(len(batch)):
                if len(by_index[i]) != VECTOR_DIMENSIONS:
                    raise RuntimeError(
                        f"Expected {VECTOR_DIMENSIONS} dimensions, got {len(by_index[i])}."
                    )
                vectors.append(by_index[i])
            self.tokens += response.usage.total_tokens
            self.seconds += elapsed
            log.info(
                "embedded %d texts: %d tokens in %.2fs",
                len(batch),
                response.usage.total_tokens,
                elapsed,
            )
        return vectors


def get_embedder() -> AzureEmbedder:
    client = get_chat_client().with_options(max_retries=5)  # backs off on 429s
    return AzureEmbedder(client, get_settings().embed_deployment)
