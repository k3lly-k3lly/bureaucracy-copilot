"""Tests for embedding questions through Jina's API (no network: a fake HTTP server)."""

import httpx
import pytest
from fastapi.testclient import TestClient

from copilot import main
from copilot.embed import JINA_MODEL, jina_embedder


def fake_jina(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_jina_embedder_returns_vectors_in_input_order():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = request.read()
        # The API may answer out of order; "index" says which input each vector belongs to.
        data = [{"index": 1, "embedding": [0.0, 1.0]}, {"index": 0, "embedding": [1.0, 0.0]}]
        return httpx.Response(200, json={"data": data})

    embed = jina_embedder("jina_test", client=fake_jina(handler))
    assert embed(["first", "second"]) == [[1.0, 0.0], [0.0, 1.0]]
    assert seen["auth"] == "Bearer jina_test"
    assert JINA_MODEL.encode() in seen["body"]


def test_jina_errors_are_raised_with_the_reason():
    embed = jina_embedder(
        "bad", client=fake_jina(lambda r: httpx.Response(401, text="invalid API key"))
    )
    with pytest.raises(httpx.HTTPStatusError, match="invalid API key"):
        embed(["hello"])


def test_api_uses_jina_when_a_key_is_set(monkeypatch):
    monkeypatch.setattr(main.settings, "jina_api_key", "jina_test")
    embed = main.get_embedder()
    assert embed.__qualname__.startswith("jina_embedder")


def test_api_says_search_unavailable_when_embedding_fails(monkeypatch):
    def broken(texts):
        request = httpx.Request("POST", "https://api.jina.ai/v1/embeddings")
        raise httpx.ConnectError("no network", request=request)

    main.app.dependency_overrides[main.get_db] = lambda: None
    main.app.dependency_overrides[main.get_embedder] = lambda: broken
    main.app.dependency_overrides[main.get_llm] = lambda: lambda messages: "unused"
    try:
        response = TestClient(main.app).post("/ask", json={"question": "How long?"})
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json()["detail"] == "Search service unavailable"
