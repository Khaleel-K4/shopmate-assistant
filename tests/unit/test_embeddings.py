"""Unit tests for E5Embeddings with a fake model: no download, no PyTorch, instant."""

from typing import Any

import numpy as np

from shopmate.rag.embeddings import E5Embeddings


class FakeEncoder:
    """Stands in for SentenceTransformer: records what it was asked, returns fixed vectors."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.options: dict[str, Any] = {}

    def encode(self, texts: list[str], **options: Any) -> np.ndarray:
        self.texts = texts
        self.options = options
        return np.array([[0.6, 0.8]] * len(texts), dtype=np.float32)


def test_query_gets_the_query_prefix() -> None:
    encoder = FakeEncoder()

    E5Embeddings(encoder).embed_query("How long is the warranty?")

    assert encoder.texts == ["query: How long is the warranty?"]


def test_documents_get_the_passage_prefix() -> None:
    encoder = FakeEncoder()

    E5Embeddings(encoder).embed_documents(["Returns within 14 days.", "Free delivery."])

    assert encoder.texts == ["passage: Returns within 14 days.", "passage: Free delivery."]


def test_vectors_are_normalized_and_no_extra_prompt_is_added() -> None:
    encoder = FakeEncoder()

    E5Embeddings(encoder).embed_query("hello")

    assert encoder.options["normalize_embeddings"] is True
    assert encoder.options["prompt"] == ""


def test_results_are_plain_python_floats() -> None:
    """psycopg and JSON need plain lists of floats, not numpy arrays."""
    embeddings = E5Embeddings(FakeEncoder())

    query_vector = embeddings.embed_query("hello")
    document_vectors = embeddings.embed_documents(["a", "b"])

    assert type(query_vector) is list
    assert all(type(value) is float for value in query_vector)
    assert len(document_vectors) == 2
    assert all(type(vector) is list for vector in document_vectors)
