"""Tests for translating English questions before searching (no Groq, no database)."""

import httpx

from copilot import search as search_module
from copilot.translate import cached, groq_translator


def test_translator_sends_the_question_and_cleans_the_reply():
    seen = []

    def fake_llm(messages):
        seen.append(messages)
        return "  „Wie hoch darf die Kaution sein?“\n"

    translate = groq_translator(fake_llm)
    assert translate("How high can the deposit be?") == "Wie hoch darf die Kaution sein?"
    assert seen[0][1] == {"role": "user", "content": "How high can the deposit be?"}
    assert "German" in seen[0][0]["content"]


def test_cache_translates_each_question_once(tmp_path):
    calls = []

    def translate(question):
        calls.append(question)
        return f"DE: {question}"

    path = tmp_path / "translations.json"
    first = cached(translate, path)
    assert first("Hello?") == "DE: Hello?"
    assert first("Hello?") == "DE: Hello?"
    second = cached(translate, path)  # a new run reads the saved file
    assert second("Hello?") == "DE: Hello?"
    assert calls == ["Hello?"]


def fake_hybrid(monkeypatch):
    calls = []

    def hybrid_search_multi(conn, wordings, embeddings, limit, topic):
        calls.append(wordings)
        return []

    monkeypatch.setattr(search_module, "hybrid_search_multi", hybrid_search_multi)
    return calls


def embed(texts):
    return [[0.0] for _ in texts]


def test_english_questions_are_also_searched_in_german(monkeypatch):
    calls = fake_hybrid(monkeypatch)
    search_module.search_question(
        None, "How much is the deposit?", embed, translate=lambda q: "Wie hoch ist die Kaution?"
    )
    assert calls == [["How much is the deposit?", "Wie hoch ist die Kaution?"]]


def test_german_questions_are_not_translated(monkeypatch):
    calls = fake_hybrid(monkeypatch)

    def must_not_translate(question):
        raise AssertionError("German questions need no translation")

    search_module.search_question(None, "Wie hoch ist die Kaution?", embed, must_not_translate)
    assert calls == [["Wie hoch ist die Kaution?"]]


def test_failed_translation_falls_back_to_the_original(monkeypatch):
    calls = fake_hybrid(monkeypatch)

    def busy(question):
        request = httpx.Request("POST", "https://api.groq.com")
        raise httpx.HTTPStatusError("429", request=request, response=httpx.Response(429))

    search_module.search_question(None, "How much is the deposit?", embed, busy)
    assert calls == [["How much is the deposit?"]]
