from kiwi_ask.ingest.gates import MIN_DOC_WORDS, is_too_short, text_hash, word_count
from kiwi_ask.ingest.report import Report
from kiwi_ask.ingest.run import PreparedDoc, chunk_document, drop_duplicates
from kiwi_ask.ingest.sources import Source


def source(stem: str) -> Source:
    return Source(
        f"{stem}.pdf", "tenancy", stem.title(), "https://x", "l", "2026-11-23"
    )


def body(words: int) -> str:
    return " ".join(f"word{i}" for i in range(words))


def test_short_document_is_too_short() -> None:
    assert is_too_short(body(MIN_DOC_WORDS - 1))
    assert not is_too_short(body(MIN_DOC_WORDS))


def test_markup_does_not_count_as_words() -> None:
    assert (
        word_count("<table><tr><td>one</td></tr></table> <!-- PageBreak --> two") == 2
    )


def test_hash_ignores_case_whitespace_and_punctuation() -> None:
    assert text_hash("The bond is  4 weeks' rent.") == text_hash(
        "the bond is\n4 weeks rent"
    )
    assert text_hash("The bond is 4 weeks") != text_hash("The bond is 2 weeks")


def test_duplicate_chunk_is_dropped_and_first_copy_kept() -> None:
    shared = "## Contact us\n\n" + body(80)
    a = PreparedDoc(
        source("a"), "sha-a", chunk_document("a", f"## A\n\n{body(90)} x\n\n{shared}")
    )
    b = PreparedDoc(
        source("b"), "sha-b", chunk_document("b", f"## B\n\n{body(90)} y\n\n{shared}")
    )
    a_ids = [c.id for c in a.chunks]
    report = Report()

    drop_duplicates([a, b], report)

    assert [c.id for c in a.chunks] == a_ids
    assert [c.id for c in b.chunks] == ["b-0"]
    assert report.duplicates == [("b-1", "a-1")]
