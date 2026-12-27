"""Ingestion: policy markdown files -> chunks -> embeddings -> policy_chunks table.

Re-running is safe and cheap:
* A file whose content hash matches what's stored is skipped (no re-embedding).
* A changed file has its old chunks replaced, never duplicated.
* A file that was deleted from data/policies/ has its chunks removed, so the
  assistant can't keep quoting a policy that no longer exists.
Everything happens in one transaction: a failure halfway leaves the old index intact.
"""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from langchain_core.embeddings import Embeddings

from shopmate.rag.chunking import chunk_markdown
from shopmate.rag.store import delete_files, get_stored_file_hashes, replace_file_chunks

# src/shopmate/rag/ingest.py -> parents[3] is the repository root.
DEFAULT_POLICIES_DIR = Path(__file__).resolve().parents[3] / "data" / "policies"


@dataclass
class IngestReport:
    """What one ingest run did, file by file."""

    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    chunk_count: int = 0  # chunks written in this run


def file_hash(text: str) -> str:
    """SHA-256 of the file's text: any edit, even one character, changes it."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ingest_policies(
    conn: psycopg.Connection,
    embeddings: Embeddings,
    directory: Path = DEFAULT_POLICIES_DIR,
) -> IngestReport:
    """Bring policy_chunks in line with the markdown files in `directory`."""
    report = IngestReport()
    paths = sorted(directory.glob("*.md"))

    with conn.transaction():
        stored_hashes = get_stored_file_hashes(conn)

        for path in paths:
            text = path.read_text(encoding="utf-8")
            current_hash = file_hash(text)
            previous_hash = stored_hashes.get(path.name)

            if previous_hash == current_hash:
                report.unchanged.append(path.name)
                continue

            chunks = chunk_markdown(path.name, text)
            vectors = embeddings.embed_documents([chunk.content for chunk in chunks])
            replace_file_chunks(conn, path.name, current_hash, chunks, vectors)
            report.chunk_count += len(chunks)
            if previous_hash is None:
                report.added.append(path.name)
            else:
                report.updated.append(path.name)

        removed = sorted(set(stored_hashes) - {path.name for path in paths})
        if removed:
            delete_files(conn, removed)
            report.removed = removed

    return report
