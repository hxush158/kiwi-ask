import re
from itertools import pairwise

from kiwi_ask.ingest.chunk import (
    MAX_TOKENS,
    MIN_TOKENS,
    chunk,
    estimate_tokens,
    split_sentences,
)
from kiwi_ask.ingest.clean import PAGE_BREAK


def paragraph(tag: str, sentences: int = 6) -> str:
    """About 15 tokens per sentence; every sentence is unique and easy to find."""
    return " ".join(
        f"Rule {tag}.{i} says the landlord must give written notice first."
        for i in range(sentences)
    )


def sentences_of(text: str) -> list[str]:
    return re.findall(
        r"Rule [\w.]+ says the landlord must give written notice first\.", text
    )


def test_heading_paths_follow_h1_to_h3() -> None:
    md = (
        f"# Rent\n\n{paragraph('a')}\n\n"
        f"## Increases\n\n{paragraph('b')}\n\n"
        f"### Notice\n\n{paragraph('c')}\n\n"
        f"## Arrears\n\n{paragraph('d')}\n"
    )
    assert [c.section for c in chunk(md)] == [
        "Rent",
        "Rent > Increases",
        "Rent > Increases > Notice",
        "Rent > Arrears",
    ]


def test_h4_does_not_start_a_new_section() -> None:
    md = f"# Rent\n\n{paragraph('a')}\n\n#### Example\n\n{paragraph('b')}\n"
    chunks = chunk(md)
    assert len(chunks) == 1
    assert "#### Example" in chunks[0].content


def test_small_section_is_merged_into_the_next() -> None:
    md = f"# Bond\n\nShort intro.\n\n## Pet bond\n\n{paragraph('a')}\n"
    chunks = chunk(md)
    assert len(chunks) == 1
    # The next section is a child, so the merged chunk keeps the deeper path,
    # and its heading stays in the text.
    assert chunks[0].section == "Bond > Pet bond"
    assert chunks[0].content.startswith("Short intro.\n\n## Pet bond\n\n")


def test_small_section_merged_into_a_sibling_keeps_its_own_path() -> None:
    md = f"## Fees\n\nNo fee.\n\n## Refunds\n\n{paragraph('a')}\n"
    chunks = chunk(md)
    assert len(chunks) == 1
    assert chunks[0].section == "Fees"
    assert "## Refunds" in chunks[0].content


def test_small_last_section_is_merged_into_the_previous_one() -> None:
    md = f"## Refunds\n\n{paragraph('a')}\n\n## Contact\n\nCall us.\n"
    chunks = chunk(md)
    assert len(chunks) == 1
    assert chunks[0].content.endswith("## Contact\n\nCall us.")


def test_every_chunk_except_a_lone_short_document_reaches_the_minimum() -> None:
    md = "\n\n".join(f"## S{i}\n\nTiny {i}." for i in range(20))
    assert all(estimate_tokens(c.content) >= MIN_TOKENS for c in chunk(md))


def test_long_section_is_split_at_paragraph_boundaries_with_overlap() -> None:
    paragraphs = [paragraph(str(i)) for i in range(12)]  # ~12 x 90 tokens
    md = "## Notice\n\n" + "\n\n".join(paragraphs) + "\n"
    chunks = chunk(md)

    assert len(chunks) >= 2
    assert all(estimate_tokens(c.content) <= MAX_TOKENS for c in chunks)
    assert all(c.section == "Notice" for c in chunks)
    # Each chunk ends with the last sentence of a whole paragraph.
    for c in chunks:
        assert any(c.content.endswith(p) for p in paragraphs)
    # The next chunk starts with whole sentences repeated from the previous one,
    # and the overlap is about 10% (not more than 15%).
    for prev, nxt in pairwise(chunks):
        repeated = [s for s in sentences_of(nxt.content) if s in prev.content]
        assert repeated, "expected overlap"
        assert nxt.content.startswith(repeated[0])
        overlap = estimate_tokens(" ".join(repeated))
        assert overlap <= 0.15 * MAX_TOKENS
    # Nothing is lost.
    all_text = " ".join(c.content for c in chunks)
    for p in paragraphs:
        for s in sentences_of(p):
            assert s in all_text


def test_rule_sentence_is_never_cut_in_the_middle() -> None:
    giant = paragraph("g", sentences=80)  # one paragraph far over MAX_TOKENS
    md = f"## Rules\n\n{giant}\n"
    chunks = chunk(md)
    assert len(chunks) >= 2
    for c in chunks:
        # Every chunk is made of whole sentences only.
        rest = re.sub(
            r"Rule [\w.]+ says the landlord must give written notice first\.",
            "",
            c.content,
        )
        assert rest.strip() == ""
        assert estimate_tokens(c.content) <= MAX_TOKENS


def test_sentence_split_keeps_abbreviations_and_section_numbers() -> None:
    text = "See s. 24 of the Act, e.g. for rent. Then apply. Rules apply."
    assert split_sentences(text) == [
        "See s. 24 of the Act, e.g. for rent.",
        "Then apply.",
        "Rules apply.",
    ]


def test_tables_are_never_split() -> None:
    rows = "\n".join(f"<tr><td>Row {i}</td><td>{'x' * 40}</td></tr>" for i in range(80))
    table = f"<table>\n{rows}\n</table>"
    md = f"## Fees\n\n{paragraph('a')}\n\n{table}\n\n{paragraph('b')}\n"
    tables = [c for c in chunk(md) if "<table>" in c.content]
    assert len(tables) == 1
    assert "</table>" in tables[0].content


def test_page_is_the_first_page_of_the_chunk() -> None:
    md = (
        f"## One\n\n{paragraph('a')}\n\n{PAGE_BREAK}\n\n"
        f"## Two\n\n{paragraph('b')}\n\n{PAGE_BREAK}\n\n{paragraph('c')}\n"
    )
    chunks = chunk(md)
    assert [(c.section, c.page) for c in chunks] == [("One", 1), ("Two", 2)]
    assert PAGE_BREAK not in "".join(c.content for c in chunks)


def test_chunking_is_deterministic() -> None:
    md = "\n\n".join(f"## S{i}\n\n{paragraph(str(i), 10)}" for i in range(8))
    assert chunk(md) == chunk(md)


def test_empty_heading_gives_way_to_the_next_section() -> None:
    # Real case from the good-renting guide: an empty H3 (a fill-in box in print)
    # followed by a new H2 and H3. The text must get the path of its own headings.
    md = (
        f"# Guide\n\n## Starting a tenancy\n\n{paragraph('a')}\n\n"
        "### Contact details for your landlord\n\n"
        f"## During a tenancy\n\n### Paying rent\n\n{paragraph('b')}\n"
    )
    chunks = chunk(md)
    assert [c.section for c in chunks] == [
        "Guide > Starting a tenancy",
        "Guide > During a tenancy > Paying rent",
    ]
    assert "Contact details" not in chunks[1].content
