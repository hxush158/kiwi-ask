"""Pipeline tests on a temporary data directory, with fakes instead of Azure."""

from pathlib import Path
from typing import Any

import pytest

from kiwi_ask.ingest import run
from kiwi_ask.ingest.chunk import CHUNKER_VERSION
from kiwi_ask.ingest.index import VECTOR_DIMENSIONS
from kiwi_ask.ingest.manifest import Manifest, load_manifest
from kiwi_ask.ingest.parse import (
    ParsedDoc,
    cache_path,
    file_sha256,
    save_cache,
    truncation_warning,
)
from kiwi_ask.ingest.report import Report
from kiwi_ask.ingest.run import Paths, prepare, publish
from kiwi_ask.ingest.sources import load_sources

CSV = """file,agency,title,url,licence,retrieved
tenancy-rent.pdf,tenancy,Increasing rent,https://t/rent,Crown copyright,2026-11-23
tenancy-index.pdf,tenancy,Index,https://t/index,Crown copyright,2026-11-23
nhc-cover.pdf,nhc,Your cover,https://n/cover,CC BY-NC 4.0,2026-11-23
"""


def guide(topic: str) -> str:
    return "\n\n".join(
        f"## {topic} part {i}\n\n"
        + " ".join(f"{topic} rule {i}.{j} applies to every tenancy." for j in range(20))
        for i in range(3)
    )


DOCS = {
    "tenancy-rent": guide("Rent"),
    "tenancy-index": "# Index\n\n- Rent\n- Bond\n",
    "nhc-cover": guide("Cover"),
}


@pytest.fixture
def paths(tmp_path: Path) -> Paths:
    p = Paths(tmp_path)
    p.sources.write_text(CSV)
    for source in load_sources(p.sources):
        raw = p.raw / source.agency / source.file
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(f"%PDF {source.stem}".encode())
    return p


def write_cache(paths: Paths, *stems: str) -> None:
    for source in load_sources(paths.sources):
        if source.stem in stems:
            raw = paths.raw / source.agency / source.file
            doc = ParsedDoc(DOCS[source.stem], 2, file_sha256(raw), "prebuilt-layout")
            save_cache(cache_path(paths.parsed, source), doc)


def flat(text: str) -> str:
    """Report text with runs of whitespace collapsed, so column widths can change."""
    return " ".join(text.split())


class FakeEmbedder:
    def __init__(self) -> None:
        self.tokens = 0
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        self.tokens += 10 * len(texts)
        return [[0.0] * VECTOR_DIMENSIONS for _ in texts]


class FakeResult:
    def __init__(self, key: str) -> None:
        self.key = key
        self.succeeded = True
        self.error_message: str | None = None


class FakeStore:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    def merge_or_upload_documents(
        self, documents: list[dict[str, Any]], **kwargs: Any
    ) -> list[Any]:
        for d in documents:
            self.docs[d["id"]] = d
        return [FakeResult(d["id"]) for d in documents]

    def delete_documents(
        self, documents: list[dict[str, Any]], **kwargs: Any
    ) -> list[Any]:
        for d in documents:
            self.docs.pop(d["id"], None)
        return [FakeResult(d["id"]) for d in documents]


def ingest(paths: Paths, embedder: FakeEmbedder, store: FakeStore, force: bool = False):
    sources = load_sources(paths.sources)
    report = Report(documents=len(sources))
    prepared = prepare(sources, paths, report, parser=None)
    publish(
        prepared,
        sources,
        load_manifest(paths.manifest),
        paths.manifest,
        embedder,
        store,
        report,
        force=force,
    )
    return report


def test_dry_run_uses_cache_only_and_skips_uncached(
    paths: Paths, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_cache(paths, "tenancy-rent", "tenancy-index")

    def no_azure(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("dry run must not call Azure")

    for name in (
        "get_docintel_client",
        "get_embedder",
        "get_search_client",
        "ensure_index",
    ):
        monkeypatch.setattr(run, name, no_azure)

    assert run.main(["--dry-run", "--data-dir", str(paths.data)]) == 0
    out = capsys.readouterr().out
    assert "documents 3" in flat(out)
    assert "pages 4" in flat(out)
    assert "tenancy-index.pdf: 3 words after cleaning (< 200)" in out
    assert "nhc-cover.pdf: not parsed (no cache)" in out
    assert "embedded" not in out


def test_dry_run_skips_cache_of_a_changed_pdf(paths: Paths) -> None:
    write_cache(paths, "tenancy-rent")
    (paths.raw / "tenancy" / "tenancy-rent.pdf").write_bytes(b"%PDF new version")
    report = Report()
    prepare(load_sources(paths.sources), paths, report, parser=None)
    assert ("tenancy-rent.pdf", "cache out of date (PDF changed)") in report.skipped


def test_parser_fills_the_cache_once(paths: Paths) -> None:
    calls: list[str] = []

    def parser(pdf: Path, sha: str) -> ParsedDoc:
        calls.append(pdf.name)
        return ParsedDoc(DOCS[pdf.stem], 1, sha, "prebuilt-layout")

    sources = load_sources(paths.sources)
    prepare(sources, paths, Report(), parser=parser)
    prepare(sources, paths, Report(), parser=parser)
    assert sorted(calls) == ["nhc-cover.pdf", "tenancy-index.pdf", "tenancy-rent.pdf"]


def test_upload_sets_every_index_field(paths: Paths) -> None:
    write_cache(paths, "tenancy-rent", "nhc-cover")
    store = FakeStore()
    report = ingest(paths, FakeEmbedder(), store)

    assert report.failed == []
    assert report.uploaded == report.embedded == report.unique_chunks == len(store.docs)
    doc = store.docs["nhc-cover-0"]
    assert doc["agency"] == "nhc"
    assert doc["doc_file"] == "nhc-cover.pdf"
    assert doc["licence"] == "CC BY-NC 4.0"
    assert doc["section"] == "Cover part 0"
    assert len(doc["content_vector"]) == VECTOR_DIMENSIONS


def test_embed_text_is_title_section_and_content(paths: Paths) -> None:
    write_cache(paths, "tenancy-rent")
    embedder = FakeEmbedder()
    ingest(paths, embedder, FakeStore())
    assert embedder.calls[0][0].startswith(
        "Increasing rent\nRent part 0\n\nRent rule 0.0"
    )


def test_unchanged_documents_are_not_re_embedded(paths: Paths) -> None:
    write_cache(paths, "tenancy-rent", "nhc-cover")
    ingest(paths, FakeEmbedder(), FakeStore())

    embedder = FakeEmbedder()
    report = ingest(paths, embedder, FakeStore())
    assert embedder.calls == []
    assert report.unchanged == 2

    report = ingest(paths, embedder, FakeStore(), force=True)
    assert len(embedder.calls) == 2


def test_chunker_version_change_re_embeds_everything(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_cache(paths, "tenancy-rent", "nhc-cover")
    ingest(paths, FakeEmbedder(), FakeStore())
    assert {
        e.chunker_version for e in load_manifest(paths.manifest).documents.values()
    } == {CHUNKER_VERSION}

    monkeypatch.setattr(run, "CHUNKER_VERSION", CHUNKER_VERSION + 1)
    embedder = FakeEmbedder()
    report = ingest(paths, embedder, FakeStore())
    assert len(embedder.calls) == 2
    assert report.unchanged == 0


def test_stale_chunks_are_deleted_when_a_document_shrinks(paths: Paths) -> None:
    write_cache(paths, "tenancy-rent")
    store = FakeStore()
    ingest(paths, FakeEmbedder(), store)
    assert "tenancy-rent-2" in store.docs

    # Same PDF hash, but the cache now yields fewer chunks (e.g. after a re-parse).
    source = load_sources(paths.sources)[0]
    raw = paths.raw / "tenancy" / "tenancy-rent.pdf"
    shorter = guide("Rent").split("## Rent part 2")[0]
    save_cache(
        cache_path(paths.parsed, source),
        ParsedDoc(shorter, 2, file_sha256(raw), "prebuilt-layout"),
    )
    report = ingest(paths, FakeEmbedder(), store)

    assert report.deleted == 1
    assert "tenancy-rent-2" not in store.docs
    assert load_manifest(paths.manifest).documents["tenancy-rent.pdf"].chunk_ids == [
        "tenancy-rent-0",
        "tenancy-rent-1",
    ]


def test_document_removed_from_sources_is_deleted_from_the_index(paths: Paths) -> None:
    write_cache(paths, "tenancy-rent", "nhc-cover")
    store = FakeStore()
    ingest(paths, FakeEmbedder(), store)

    paths.sources.write_text("\n".join(CSV.splitlines()[:2]) + "\n")  # drop nhc-cover
    report = ingest(paths, FakeEmbedder(), store)

    assert not any(key.startswith("nhc-cover") for key in store.docs)
    assert "nhc-cover.pdf" not in load_manifest(paths.manifest).documents
    assert report.deleted == 3


def test_manifest_is_not_written_when_upload_fails(paths: Paths) -> None:
    write_cache(paths, "tenancy-rent")

    class FailingStore(FakeStore):
        def merge_or_upload_documents(
            self, documents: list[dict[str, Any]], **kwargs: Any
        ) -> list[Any]:
            results = [FakeResult(d["id"]) for d in documents]
            results[0].succeeded, results[0].error_message = False, "throttled"
            return results

    report = ingest(paths, FakeEmbedder(), FailingStore())
    assert report.failed == [
        ("tenancy-rent.pdf", "1 failed: tenancy-rent-0: throttled")
    ]
    assert load_manifest(paths.manifest) == Manifest()


def test_truncation_warning_needs_more_than_half_two_page_documents() -> None:
    assert truncation_warning([2, 2, 2, 5]) is not None
    assert truncation_warning([2, 2, 5, 5]) is None  # exactly half: no warning
    assert truncation_warning([2, 2] + [5] * 17) is None  # real 2-page factsheets
    assert truncation_warning([]) is None


def test_dry_run_reports_truncation_warning(paths: Paths) -> None:
    for source in load_sources(paths.sources):
        raw = paths.raw / source.agency / source.file
        doc = ParsedDoc(DOCS[source.stem], 2, file_sha256(raw), "prebuilt-layout")
        save_cache(cache_path(paths.parsed, source), doc)
    report = Report()
    prepare(load_sources(paths.sources), paths, report, parser=None)
    assert len(report.warnings) == 1
    assert "3 of 3 documents have exactly 2 pages" in report.warnings[0]


def test_report_separates_chunks_before_and_after_dedup() -> None:
    report = Report(unique_chunks=199, duplicates=[("a-1", "b-2")] * 3)
    out = report.render()
    assert "chunks (before dedup) 202" in flat(out)
    assert "duplicates 3" in flat(out)
    assert "unique chunks 199" in flat(out)
