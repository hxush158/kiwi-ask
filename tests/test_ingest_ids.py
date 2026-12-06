import pytest

from kiwi_ask.ingest.run import chunk_document
from kiwi_ask.ingest.upload import chunk_id

MD = "\n\n".join(
    f"## Section {i}\n\n"
    + " ".join(f"Sentence {i}.{j} about bonds." for j in range(30))
    for i in range(4)
)


def test_ids_are_stem_dash_index() -> None:
    chunks = chunk_document("tenancy-pet-bond", MD)
    assert [c.id for c in chunks] == [
        f"tenancy-pet-bond-{i}" for i in range(len(chunks))
    ]


def test_ids_are_stable_across_runs() -> None:
    first = chunk_document("tenancy-pet-bond", MD)
    second = chunk_document("tenancy-pet-bond", MD)
    assert [(c.id, c.chunk.content) for c in first] == [
        (c.id, c.chunk.content) for c in second
    ]


def test_invalid_key_characters_are_rejected() -> None:
    with pytest.raises(ValueError):
        chunk_id("nhc guide.v2", 0)
