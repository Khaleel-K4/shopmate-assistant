"""Unit test for how the pipeline wires its steps together (every real piece faked)."""

from contextlib import contextmanager
from typing import Any

import pytest

from shopmate.rag import pipeline
from shopmate.rag.answer import RagAnswer
from shopmate.rag.store import RetrievedChunk

CHUNK = RetrievedChunk("warranty.md", "Warranty period", "TVs: 2 years", 0.9)


def test_search_uses_the_translation_but_the_answer_gets_the_original(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    @contextmanager
    def fake_connection():
        yield "fake-connection"

    def fake_retrieve(conn: Any, embeddings: Any, query: str) -> list[RetrievedChunk]:
        calls["searched"] = query
        return [CHUNK]

    def fake_answer(question: str, chunks: list[RetrievedChunk], model: Any) -> RagAnswer:
        calls["answered"] = question
        calls["chunks"] = chunks
        return RagAnswer("سنتان [warranty.md]", ["warranty.md"], True)

    monkeypatch.setattr(pipeline, "get_translation_model", lambda: "lite-model")
    monkeypatch.setattr(pipeline, "get_answer_model", lambda: "main-model")
    monkeypatch.setattr(pipeline, "get_embeddings", lambda: "embeddings")
    monkeypatch.setattr(pipeline, "get_connection", fake_connection)
    monkeypatch.setattr(
        pipeline, "to_english_search_query", lambda question, model: "TV warranty length?"
    )
    monkeypatch.setattr(pipeline, "retrieve", fake_retrieve)
    monkeypatch.setattr(pipeline, "answer_question", fake_answer)

    result = pipeline.answer_policy_question("ما هي مدة الكفالة على التلفزيون؟")

    assert calls["searched"] == "TV warranty length?"
    assert calls["answered"] == "ما هي مدة الكفالة على التلفزيون؟"
    assert calls["chunks"] == [CHUNK]
    assert result.citations == ["warranty.md"]


def test_search_policies_searches_with_the_english_translation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The agent's tool uses this too: an Arabic query is still searched in English."""
    searched: list[str] = []

    @contextmanager
    def fake_connection():
        yield "fake-connection"

    def fake_retrieve(conn: Any, embeddings: Any, query: str) -> list[RetrievedChunk]:
        searched.append(query)
        return [CHUNK]

    monkeypatch.setattr(pipeline, "get_translation_model", lambda: "lite-model")
    monkeypatch.setattr(pipeline, "get_embeddings", lambda: "embeddings")
    monkeypatch.setattr(pipeline, "get_connection", fake_connection)
    monkeypatch.setattr(
        pipeline, "to_english_search_query", lambda question, model: "TV warranty length?"
    )
    monkeypatch.setattr(pipeline, "retrieve", fake_retrieve)

    assert pipeline.search_policies("قديش الكفالة على التلفزيون؟") == [CHUNK]
    assert searched == ["TV warranty length?"]
