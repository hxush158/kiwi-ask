# M1 T2: ingestion (owns the index)

Read first: `AGENTS.md`, then `docs/specs/m1-rag.md` sections **Ingestion**, **Index schema**
and **Configuration**. The spec wins if this brief and the spec disagree; say so in the PR.

## Goal

`uv run python -m kiwi_ask.ingest` turns the 19 PDFs listed in `data/sources.csv` into
chunks in the `kiwiask-m1` Azure AI Search index, and prints a report.

## You own

- `src/kiwi_ask/ingest/` (package with `__main__.py`): index definition, parse, clean,
  chunk, embed, upload, report. Split into small modules, e.g. `index.py`, `parse.py`,
  `clean.py`, `chunk.py`, `run.py`.
- `tests/test_ingest_*.py`.

Do not edit `models.py`, `common/` or `pyproject.toml`. If you need a change there, stop and
ask. Dependencies are already installed (T0).

## Requirements

- Index: create or update `kiwiask-m1` exactly as the spec's schema table, including the
  1536-dim HNSW cosine vector field, the `en.microsoft` analyzer on `content` and the
  semantic configuration named `default`. Creating the index is idempotent.
- Parse with Document Intelligence `prebuilt-layout`, markdown output, keyless
  (`get_credential()`). Cache each result under `data/parsed/<agency>/<stem>.json`; reuse
  the cache unless `--reparse` is passed (free tier: 500 pages/month).
- Clean, chunk, embed and apply the quality gates exactly as spec steps 2–5. Keep the
  chunking functions pure (text in, chunks out) so they are easy to test.
- Upload with merge-or-upload. Keep a local manifest of file hashes
  (`data/parsed/manifest.json`) so unchanged documents are not re-embedded; `--force`
  re-embeds everything.
- `--dry-run`: parse (from cache), clean and chunk, print the report, no embedding or upload.
- Report: documents, pages, chunks, skipped (with reason), duplicates, embedded, uploaded.

## Tests (no Azure calls)

- Cleaning: printed URLs in parentheses, headers/footers and "In this section" lists removed.
- Chunking: heading paths; small sections merged; long sections split at paragraph
  boundaries with overlap; a rule sentence is never cut in the middle.
- Quality gates: short document skipped; duplicate chunk dropped.
- IDs are `<file stem>-<chunk index>` and stable across runs.
- Index definition matches the schema (field names, types, vector dims, semantic config).
- Use small markdown fixtures written in the tests, not the real PDFs.

## Done when

- `make verify` passes.
- `--dry-run` works on Hui's machine from the parse cache. Hui runs the real ingestion;
  you do not run commands that create or change Azure resources.
- PR to `main` describing design choices, the report from Hui's run (paste it when he
  gives it to you) and anything in the spec you think is wrong.
