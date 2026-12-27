"""SQL for the policy_chunks table: storing chunks and finding the nearest ones.

Vectors are sent to Postgres as text like '[0.12,-0.03,...]' and cast with ::vector.
That's pgvector's own text format, so no extra Python package is needed for it.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import psycopg

from shopmate.rag.chunking import Chunk


@dataclass(frozen=True)
class RetrievedChunk:
    source_file: str
    heading: str
    content: str
    score: float  # cosine similarity: higher = closer in meaning (at most 1.0)


def to_pgvector(vector: Sequence[float]) -> str:
    """Format a vector in pgvector's text format: '[1.0,2.5,-0.25]'."""
    return "[" + ",".join(str(float(value)) for value in vector) + "]"


def get_stored_file_hashes(conn: psycopg.Connection) -> dict[str, str]:
    """Return {source_file: file_hash} for every file currently in the table."""
    rows = conn.execute("SELECT DISTINCT source_file, file_hash FROM policy_chunks").fetchall()
    return dict(rows)


def replace_file_chunks(
    conn: psycopg.Connection,
    source_file: str,
    file_hash: str,
    chunks: list[Chunk],
    vectors: list[list[float]],
) -> None:
    """Swap all stored chunks of one file for new ones (call inside a transaction).

    Delete-then-insert is simpler than working out which chunks changed, and inside
    one transaction no search ever sees the file half-replaced.
    """
    delete_files(conn, [source_file])
    rows = [
        (c.source_file, c.heading, c.chunk_index, c.content, file_hash, to_pgvector(v))
        for c, v in zip(chunks, vectors, strict=True)
    ]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO policy_chunks"
            " (source_file, heading, chunk_index, content, file_hash, embedding)"
            " VALUES (%s, %s, %s, %s, %s, %s::vector)",
            rows,
        )


def delete_files(conn: psycopg.Connection, source_files: list[str]) -> None:
    """Remove every chunk that belongs to the given files."""
    conn.execute("DELETE FROM policy_chunks WHERE source_file = ANY(%s)", (source_files,))


def find_nearest_chunks(
    conn: psycopg.Connection, query_vector: list[float], k: int
) -> list[RetrievedChunk]:
    """Return the k chunks whose embeddings are closest to `query_vector`, best first.

    `<=>` is pgvector's cosine *distance* (0 = same direction). Similarity is
    1 - distance, the same number the E5 tests print.
    """
    rows = conn.execute(
        """
        SELECT source_file, heading, content, 1 - (embedding <=> %(query)s::vector) AS score
        FROM policy_chunks
        ORDER BY embedding <=> %(query)s::vector
        LIMIT %(k)s
        """,
        {"query": to_pgvector(query_vector), "k": k},
    ).fetchall()
    return [RetrievedChunk(*row) for row in rows]
