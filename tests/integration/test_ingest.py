"""Integration tests for policy ingestion against the real database.

Opt-in: uv run pytest -m integration
Uses fake embeddings (no model download) and runs inside ONE transaction that is
rolled back at the end, so the real policy_chunks rows are untouched afterwards.
"""

import shutil
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from langchain_core.embeddings import Embeddings

from shopmate.db.connection import get_connection
from shopmate.db.migrations import apply_migrations
from shopmate.rag.embeddings import EMBEDDING_DIMENSIONS
from shopmate.rag.ingest import DEFAULT_POLICIES_DIR, ingest_policies

pytestmark = pytest.mark.integration


class FakeEmbeddings(Embeddings):
    """Every text gets the same unit vector: enough to test storage, not search."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1)


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    """A connection whose work is always rolled back, even if the test fails."""
    with get_connection(autocommit=True) as setup:
        apply_migrations(setup)

    connection = get_connection()
    try:
        connection.execute("DELETE FROM policy_chunks")  # start empty (rolled back later)
        yield connection
    finally:
        connection.rollback()
        connection.close()


def count_rows(conn: psycopg.Connection) -> int:
    return conn.execute("SELECT count(*) FROM policy_chunks").fetchone()[0]


def test_second_run_changes_nothing(conn: psycopg.Connection) -> None:
    first = ingest_policies(conn, FakeEmbeddings())
    rows_after_first = count_rows(conn)
    second = ingest_policies(conn, FakeEmbeddings())

    assert len(first.added) == len(list(DEFAULT_POLICIES_DIR.glob("*.md")))
    assert rows_after_first == first.chunk_count
    assert second.added == second.updated == second.removed == []
    assert second.chunk_count == 0
    assert count_rows(conn) == rows_after_first  # no duplicates


def test_changed_and_deleted_files_are_handled(conn: psycopg.Connection, tmp_path: Path) -> None:
    policies = tmp_path / "policies"
    shutil.copytree(DEFAULT_POLICIES_DIR, policies)
    ingest_policies(conn, FakeEmbeddings(), policies)

    with (policies / "returns.md").open("a", encoding="utf-8") as file:
        file.write("\n## New section\n\nA brand-new rule.\n")
    (policies / "privacy.md").unlink()
    report = ingest_policies(conn, FakeEmbeddings(), policies)

    assert report.updated == ["returns.md"]
    assert report.removed == ["privacy.md"]
    files = {row[0] for row in conn.execute("SELECT source_file FROM policy_chunks")}
    assert "privacy.md" not in files
    headings = {row[0] for row in conn.execute("SELECT heading FROM policy_chunks")}
    assert "New section" in headings
