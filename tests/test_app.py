from collections.abc import Iterator
from typing import Any, cast

import pytest
from azure.core.exceptions import AzureError
from fakes import FakeChat, FakeSearch, make_chunk
from fastapi.testclient import TestClient
from openai import OpenAIError

from kiwi_ask.answer import Answer, Citation
from kiwi_ask.app import main
from kiwi_ask.app.main import app, get_chat, get_search_client, get_settings
from kiwi_ask.common.config import Settings

SETTINGS = Settings(
    azure_openai_endpoint="https://example.invalid",
    chat_deployment="chat-test",
    embed_deployment="embed-test",
    search_endpoint="https://example.invalid",
    search_index="kiwiask-m1",
    docintel_endpoint=None,
    min_reranker_score=1.5,
)

CHUNK = make_chunk("rent-0", "Landlords can only increase rent once every 12 months.")
ANSWER = Answer(
    answered=True,
    answer="Once every 12 months.",
    citations=[Citation(chunk_id="rent-0", quote="once every 12 months")],
)


SEARCH_CLIENT = cast(Any, object())  # never used: search_detailed is faked


@pytest.fixture
def search(monkeypatch: pytest.MonkeyPatch) -> FakeSearch:
    fake = FakeSearch([CHUNK])
    monkeypatch.setattr(main, "search_detailed", fake)
    return fake


@pytest.fixture
def chat() -> FakeChat:
    return FakeChat(ANSWER)


@pytest.fixture
def client(search: FakeSearch, chat: FakeChat) -> Iterator[TestClient]:
    app.dependency_overrides[get_chat] = chat.as_client
    app.dependency_overrides[get_search_client] = lambda: SEARCH_CLIENT
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_healthz_needs_no_azure() -> None:
    # No overrides: any Azure dependency would fail here.
    response = TestClient(app).get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ask_response_shape(client: TestClient) -> None:
    response = client.post("/ask", json={"question": "Rent rise?", "agency": None})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "answered",
        "answer",
        "citations",
        "notices",
        "timings_ms",
        "usage",
    }
    assert body["answered"] is True
    assert body["citations"] == [
        {
            "title": "Title rent-0",
            "agency": "tenancy",
            "url": "https://example.govt.nz/rent-0",
            "section": "Section rent-0",
            "quote": "once every 12 months",
        }
    ]
    assert body["notices"][-1] == "This is not legal advice."
    assert set(body["timings_ms"]) == {"rewrite", "search", "answer"}
    assert set(body["usage"]) == {"rewrite", "answer"}


def test_ask_logs_one_line_without_content(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger="kiwi_ask.request"):
        client.post("/ask", json={"question": "Secret question text?"})
    lines = [r.getMessage() for r in caplog.records if r.name == "kiwi_ask.request"]
    assert len(lines) == 1
    assert '"answered": true' in lines[0]
    assert "Secret question text" not in lines[0]
    assert "Landlords can only" not in lines[0]
    assert "Once every 12 months." not in lines[0]


def test_ask_calls_retrieval_with_shared_clients(
    client: TestClient, search: FakeSearch, chat: FakeChat
) -> None:
    client.post("/ask", json={"question": "Rent rise?", "agency": "tenancy"})
    assert len(search.calls) == 1
    query, agency, kwargs = search.calls[0]
    assert (query, agency) == ("Rent rise?", "tenancy")
    assert kwargs == {
        "llm": chat,
        "search_client": SEARCH_CLIENT,
        "settings": SETTINGS,
    }


def test_invalid_agency_is_422(client: TestClient) -> None:
    response = client.post("/ask", json={"question": "Hi", "agency": "acc"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (AzureError("search-secret-detail"), "Search call failed."),
        (OpenAIError("model-secret-detail"), "Model call failed."),
    ],
)
def test_upstream_errors_are_502_without_details(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    detail: str,
) -> None:
    def failing_search(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(main, "search_detailed", failing_search)
    response = client.post("/ask", json={"question": "Rent rise?"})
    assert response.status_code == 502
    assert response.json() == {"detail": detail}
    assert str(error) not in response.text
