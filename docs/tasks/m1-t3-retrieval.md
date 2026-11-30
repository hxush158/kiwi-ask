# M1 T3: retrieval (read only)

Read first: `AGENTS.md`, then `docs/specs/m1-rag.md` sections **Retrieval**, **Index schema**
and **Decisions** D5–D6. The spec wins if this brief and the spec disagree; say so in the PR.

## Goal

`kiwi_ask.retrieval.search()` returns the best chunks for a question in English or Chinese.

```python
def search(query: str, agency: Agency | None = None, top: int = 5) -> list[RetrievedChunk]
```

## You own

- `src/kiwi_ask/retrieval.py`
- `tests/test_retrieval.py`

Read the index only. Never create, change or delete the index or documents (T2 owns it).
Do not edit `models.py`, `common/` or `pyproject.toml`; stop and ask if you need to.

## Requirements

- Query rewrite: if the question is not English, ask `CHAT_DEPLOYMENT` (low reasoning
  effort, short output) for a short English search query. English questions skip the model
  call. Detect "not English" cheaply (e.g. any CJK character), not with a model.
- Embed the **original** question with `EMBED_DEPLOYMENT` for the vector part.
- One hybrid query: keyword text = rewritten query; vector query on `content_vector` with
  `k_nearest_neighbors=50`; `query_type="semantic"` with configuration `default`; return
  `top` results as `RetrievedChunk`, including `reranker_score`.
- Optional `agency` filter (OData `agency eq 'tenancy'`); validate the value against `Agency`.
- Keep the model and search clients injectable (parameters with defaults from
  `common/`) so tests can pass fakes.
- Return timings for the rewrite and search steps in a way T4 can read, e.g. a
  `SearchResult` dataclass with `chunks` and `timings_ms`, plus the plain `search()`
  wrapper above. Explain the choice in the PR.

## Tests (no Azure calls)

- English question: no rewrite call; keyword text equals the question.
- Chinese question: rewrite called once; keyword text is the rewrite; vector built from the
  original question.
- Agency filter is passed through; an invalid agency raises `ValueError`.
- Search results map to `RetrievedChunk` with `reranker_score`.

## Done when

- `make verify` passes.
- A small script or `__main__` that Hui can run against the real index after T2:
  `uv run python -m kiwi_ask.retrieval "Can my landlord raise the rent after 8 months?"`
  prints id, section and reranker score for each result. Also try the Chinese version.
- PR to `main` with the results of those two runs once Hui shares them.
