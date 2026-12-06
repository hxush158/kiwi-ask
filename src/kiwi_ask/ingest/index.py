"""Definition of the `kiwiask-m1` index (M1 spec, "Index schema"). Ingestion owns it."""

from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    HnswParameters,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
    VectorSearch,
    VectorSearchAlgorithmMetric,
    VectorSearchProfile,
)

VECTOR_DIMENSIONS = 1536
HNSW_CONFIG = "hnsw-cosine"
VECTOR_PROFILE = "vector-default"
SEMANTIC_CONFIG = "default"


def build_index(name: str) -> SearchIndex:
    """Pure: the index definition, so tests can check it without Azure."""
    string = SearchFieldDataType.String
    fields = [
        SimpleField(name="id", type=string, key=True),
        SimpleField(name="doc_file", type=string, filterable=True),
        SimpleField(name="agency", type=string, filterable=True, facetable=True),
        SearchableField(name="title"),
        SearchableField(name="section"),
        SearchableField(name="content", analyzer_name="en.microsoft"),
        SearchField(
            name="content_vector",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            # Not returned in results: retrieval never needs the raw vector.
            retrievable=False,
            vector_search_dimensions=VECTOR_DIMENSIONS,
            vector_search_profile_name=VECTOR_PROFILE,
        ),
        SimpleField(name="url", type=string),
        SimpleField(name="licence", type=string),
        SimpleField(name="retrieved", type=string),
        SimpleField(name="page", type=SearchFieldDataType.Int32),
    ]
    vector_search = VectorSearch(
        algorithms=[
            HnswAlgorithmConfiguration(
                name=HNSW_CONFIG,
                parameters=HnswParameters(metric=VectorSearchAlgorithmMetric.COSINE),
            )
        ],
        profiles=[
            VectorSearchProfile(
                name=VECTOR_PROFILE, algorithm_configuration_name=HNSW_CONFIG
            )
        ],
    )
    semantic_search = SemanticSearch(
        default_configuration_name=SEMANTIC_CONFIG,
        configurations=[
            SemanticConfiguration(
                name=SEMANTIC_CONFIG,
                prioritized_fields=SemanticPrioritizedFields(
                    title_field=SemanticField(field_name="title"),
                    content_fields=[
                        SemanticField(field_name="section"),
                        SemanticField(field_name="content"),
                    ],
                ),
            )
        ],
    )
    return SearchIndex(
        name=name,
        fields=fields,
        vector_search=vector_search,
        semantic_search=semantic_search,
    )


def ensure_index(client: SearchIndexClient, name: str) -> None:
    """Create or update the index; safe to call on every run."""
    client.create_or_update_index(build_index(name))
