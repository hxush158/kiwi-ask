"""Ingestion pipeline: parse -> clean -> chunk -> quality gates -> embed -> upload.

Modes:
- full (default): everything; only documents whose chunks changed are embedded.
- `--dry-run`: parse cache only, clean, chunk, report. No Azure calls at all.
- `--parse-only`: parse what is missing from the cache, clean, chunk, report.
"""

import argparse
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from azure.core.exceptions import AzureError
from openai import OpenAIError

from kiwi_ask.common.azure import get_index_client, get_search_client
from kiwi_ask.common.config import get_settings
from kiwi_ask.ingest.chunk import CHUNKER_VERSION, Chunk, chunk
from kiwi_ask.ingest.clean import clean
from kiwi_ask.ingest.embed import Embedder, embed_text, get_embedder
from kiwi_ask.ingest.gates import MIN_DOC_WORDS, is_too_short, text_hash, word_count
from kiwi_ask.ingest.index import ensure_index
from kiwi_ask.ingest.manifest import DocEntry, Manifest, load_manifest, save_manifest
from kiwi_ask.ingest.parse import (
    ParsedDoc,
    cache_path,
    file_sha256,
    get_docintel_client,
    load_cache,
    parse_pdf,
    save_cache,
    truncation_warning,
)
from kiwi_ask.ingest.report import Report
from kiwi_ask.ingest.sources import Source, load_sources
from kiwi_ask.ingest.upload import (
    DocumentStore,
    chunk_id,
    delete,
    index_document,
    upload,
)

log = logging.getLogger(__name__)

# Errors that fail one document but should not stop the others.
DOCUMENT_ERRORS = (AzureError, OpenAIError, OSError, RuntimeError)

Parser = Callable[[Path, str], ParsedDoc]  # (pdf path, sha256) -> parsed document


@dataclass(frozen=True)
class Paths:
    data: Path

    @property
    def sources(self) -> Path:
        return self.data / "sources.csv"

    @property
    def raw(self) -> Path:
        return self.data / "raw"

    @property
    def parsed(self) -> Path:
        return self.data / "parsed"

    @property
    def manifest(self) -> Path:
        return self.parsed / "manifest.json"


@dataclass(frozen=True)
class PreparedChunk:
    id: str
    chunk: Chunk
    hash: str


@dataclass
class PreparedDoc:
    source: Source
    sha256: str
    chunks: list[PreparedChunk]


@dataclass
class Prepared:
    docs: list[PreparedDoc]
    # Files whose chunks should leave the index (e.g. now under the word limit).
    # Files that failed to parse are not here: their existing chunks are kept.
    remove: set[str]


def chunk_document(stem: str, cleaned: str) -> list[PreparedChunk]:
    """IDs are numbered before duplicates are dropped, so they stay stable."""
    return [
        PreparedChunk(id=chunk_id(stem, i), chunk=c, hash=text_hash(c.content))
        for i, c in enumerate(chunk(cleaned))
    ]


def drop_duplicates(docs: list[PreparedDoc], report: Report) -> None:
    """Keep the first chunk with a given normalised text (sources.csv order)."""
    seen: dict[str, str] = {}
    for doc in docs:
        kept: list[PreparedChunk] = []
        for c in doc.chunks:
            if c.hash in seen:
                report.duplicates.append((c.id, seen[c.hash]))
            else:
                seen[c.hash] = c.id
                kept.append(c)
        doc.chunks = kept


def prepare(
    sources: list[Source],
    paths: Paths,
    report: Report,
    parser: Parser | None,
    reparse: bool = False,
) -> Prepared:
    """Parse (or read the cache), clean, chunk and apply the quality gates.

    `parser=None` means cache only: documents without a usable cache are skipped.
    """
    docs: list[PreparedDoc] = []
    remove: set[str] = set()
    parse_seconds = 0.0
    chunk_seconds = 0.0
    page_counts: list[int] = []
    for source in sources:
        raw = paths.raw / source.agency / source.file
        if not raw.exists():
            report.skipped.append((source.file, "raw file missing"))
            continue
        sha = file_sha256(raw)
        cached = None if reparse else load_cache(cache_path(paths.parsed, source))
        if cached is not None and cached.file_sha256 != sha:
            if parser is None:
                report.skipped.append((source.file, "cache out of date (PDF changed)"))
                continue
            cached = None
        if cached is None:
            if parser is None:
                report.skipped.append((source.file, "not parsed (no cache)"))
                continue
            began = time.perf_counter()
            try:
                cached = parser(raw, sha)
            except DOCUMENT_ERRORS as e:
                report.failed.append((source.file, f"parse: {type(e).__name__}: {e}"))
                continue
            finally:
                parse_seconds += time.perf_counter() - began
            save_cache(cache_path(paths.parsed, source), cached)
            report.parsed += 1

        report.pages += cached.page_count
        page_counts.append(cached.page_count)
        began = time.perf_counter()
        cleaned = clean(cached.content)
        if is_too_short(cleaned):
            words = word_count(cleaned)
            report.skipped.append(
                (source.file, f"{words} words after cleaning (< {MIN_DOC_WORDS})")
            )
            remove.add(source.file)
            continue
        docs.append(PreparedDoc(source, sha, chunk_document(source.stem, cleaned)))
        chunk_seconds += time.perf_counter() - began

    warning = truncation_warning(page_counts)
    if warning:
        log.warning(warning)
        report.warnings.append(warning)

    drop_duplicates(docs, report)
    report.unique_chunks = sum(len(d.chunks) for d in docs)
    if parse_seconds:
        report.seconds["parse"] = parse_seconds
    report.seconds["clean+chunk"] = chunk_seconds
    return Prepared(docs=docs, remove=remove)


def publish(
    prepared: Prepared,
    sources: list[Source],
    manifest: Manifest,
    manifest_path: Path,
    embedder: Embedder,
    store: DocumentStore,
    report: Report,
    force: bool = False,
) -> None:
    """Embed and upload changed documents; delete chunks that no longer exist.

    The manifest entry for a document is written only after it fully succeeds.
    """
    embed_seconds = 0.0
    upload_seconds = 0.0
    tokens_before = embedder.tokens
    for doc in prepared.docs:
        file = doc.source.file
        entry = DocEntry(doc.sha256, CHUNKER_VERSION, [c.id for c in doc.chunks])
        if not force and manifest.is_current(file, entry):
            report.unchanged += 1
            continue
        try:
            began = time.perf_counter()
            vectors = embedder.embed(
                [
                    embed_text(doc.source.title, c.chunk.section, c.chunk.content)
                    for c in doc.chunks
                ]
            )
            embed_seconds += time.perf_counter() - began
            report.embedded += len(vectors)

            began = time.perf_counter()
            documents = [
                index_document(
                    doc.source, c.id, c.chunk.section, c.chunk.content, c.chunk.page, v
                )
                for c, v in zip(doc.chunks, vectors, strict=True)
            ]
            failures = upload(store, documents)
            report.uploaded += len(documents) - len(failures)
            old = manifest.documents.get(file)
            stale = sorted(set(old.chunk_ids) - set(entry.chunk_ids)) if old else []
            failures += delete(store, stale)
            report.deleted += len(stale)
            upload_seconds += time.perf_counter() - began
        except DOCUMENT_ERRORS as e:
            report.failed.append((file, f"{type(e).__name__}: {e}"))
            continue
        if failures:
            report.failed.append((file, f"{len(failures)} failed: {failures[0]}"))
            continue
        manifest.documents[file] = entry
        save_manifest(manifest_path, manifest)

    # Documents dropped by a quality gate or removed from sources.csv.
    current = {s.file for s in sources}
    for file in sorted(manifest.documents):
        if file in prepared.remove or file not in current:
            ids = manifest.documents[file].chunk_ids
            failures = delete(store, ids)
            if failures:
                report.failed.append((file, f"delete: {failures[0]}"))
                continue
            report.deleted += len(ids)
            del manifest.documents[file]
            save_manifest(manifest_path, manifest)

    report.embed_tokens = embedder.tokens - tokens_before
    report.seconds["embed"] = embed_seconds
    report.seconds["upload"] = upload_seconds


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m kiwi_ask.ingest",
        description="Ingest data/sources.csv into the M1 search index.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="use the parse cache only; clean, chunk and report; no Azure calls",
    )
    mode.add_argument(
        "--parse-only",
        action="store_true",
        help="parse documents missing from the cache, then clean, chunk and report",
    )
    parser.add_argument(
        "--reparse",
        action="store_true",
        help="ignore the parse cache (Document Intelligence S0: paid per page)",
    )
    parser.add_argument(
        "--force", action="store_true", help="re-embed and upload every document"
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args(argv)
    if args.dry_run and args.reparse:
        parser.error("--reparse cannot be used with --dry-run (dry runs never parse)")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    for noisy in ("azure", "httpx", "httpx2"):  # request logs would repeat every call
        logging.getLogger(noisy).setLevel(logging.WARNING)

    paths = Paths(args.data_dir)
    sources = load_sources(paths.sources)
    mode = "dry-run" if args.dry_run else "parse-only" if args.parse_only else "full"
    report = Report(mode=mode, documents=len(sources))

    parser: Parser | None = None
    if not args.dry_run:
        client = get_docintel_client()
        parser = partial(parse_pdf, client)

    prepared = prepare(sources, paths, report, parser, reparse=args.reparse)

    if mode == "full":
        ensure_index(get_index_client(), get_settings().search_index)
        publish(
            prepared,
            sources,
            load_manifest(paths.manifest),
            paths.manifest,
            get_embedder(),
            get_search_client(),
            report,
            force=args.force,
        )

    print(report.render())
    return 1 if report.failed else 0
