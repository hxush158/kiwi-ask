from kiwi_ask.ingest.index import VECTOR_DIMENSIONS, build_index


def fields_by_name():
    index = build_index("kiwiask-m1")
    return index, {f.name: f for f in index.fields}


def test_field_names_and_types_match_the_spec() -> None:
    index, fields = fields_by_name()
    assert index.name == "kiwiask-m1"
    assert {name: f.type for name, f in fields.items()} == {
        "id": "Edm.String",
        "doc_file": "Edm.String",
        "agency": "Edm.String",
        "title": "Edm.String",
        "section": "Edm.String",
        "content": "Edm.String",
        "content_vector": "Collection(Edm.Single)",
        "url": "Edm.String",
        "licence": "Edm.String",
        "retrieved": "Edm.String",
        "page": "Edm.Int32",
    }


def test_field_attributes_match_the_spec() -> None:
    _, f = fields_by_name()
    assert f["id"].key
    assert f["doc_file"].filterable
    assert f["agency"].filterable and f["agency"].facetable
    assert f["title"].searchable and f["section"].searchable
    assert f["content"].searchable
    assert f["content"].analyzer_name == "en.microsoft"


def test_vector_field_is_1536_dim_hnsw_cosine() -> None:
    index, f = fields_by_name()
    vector = f["content_vector"]
    assert VECTOR_DIMENSIONS == 1536
    assert vector.vector_search_dimensions == 1536
    assert index.vector_search is not None
    profiles = {p.name: p for p in index.vector_search.profiles or []}
    profile = profiles[vector.vector_search_profile_name or ""]
    algorithms = {a.name: a for a in index.vector_search.algorithms or []}
    algorithm = algorithms[profile.algorithm_configuration_name]
    assert algorithm.kind == "hnsw"
    assert algorithm.parameters.metric == "cosine"  # type: ignore[attr-defined]


def test_semantic_configuration_default() -> None:
    index, _ = fields_by_name()
    semantic = index.semantic_search
    assert semantic is not None
    assert semantic.default_configuration_name == "default"
    configs = {c.name: c for c in semantic.configurations or []}
    prioritized = configs["default"].prioritized_fields
    assert prioritized.title_field is not None
    assert prioritized.title_field.field_name == "title"
    assert [f.field_name for f in prioritized.content_fields or []] == [
        "section",
        "content",
    ]
