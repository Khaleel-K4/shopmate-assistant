"""Unit tests for markdown chunking and the pgvector text format."""

from shopmate.rag.chunking import MAX_CHUNK_CHARS, chunk_markdown, split_long_text
from shopmate.rag.ingest import DEFAULT_POLICIES_DIR
from shopmate.rag.store import to_pgvector

SAMPLE = """# Returns Policy

Last updated: today.

## Return window

You can return a product within 14 days.

## Empty section

## Refunds

Refunds go to the original card.
"""


def test_one_chunk_per_section_with_title_in_front() -> None:
    chunks = chunk_markdown("returns.md", SAMPLE)

    assert [c.heading for c in chunks] == ["Introduction", "Return window", "Refunds"]
    assert chunks[1].content == (
        "Returns Policy > Return window\nYou can return a product within 14 days."
    )
    assert all(c.source_file == "returns.md" for c in chunks)


def test_empty_sections_are_dropped_and_indexes_have_no_gaps() -> None:
    chunks = chunk_markdown("returns.md", SAMPLE)

    assert "Empty section" not in [c.heading for c in chunks]
    assert [c.chunk_index for c in chunks] == [0, 1, 2]


def test_file_name_is_the_title_when_there_is_no_h1() -> None:
    chunks = chunk_markdown("notes.md", "## Only section\nSome text.")

    assert chunks[0].content.startswith("notes.md > Only section\n")


def test_long_section_is_split_on_line_boundaries() -> None:
    lines = [f"Line number {i} of a very long section." for i in range(100)]
    chunks = chunk_markdown("long.md", "# Long\n\n## Big\n" + "\n".join(lines), max_chars=300)

    assert len(chunks) > 1
    assert all(len(c.content) <= 300 for c in chunks)
    assert all(c.heading == "Big" for c in chunks)
    # Nothing lost: every original line appears in exactly one chunk.
    joined = "\n".join(c.content for c in chunks)
    assert all(joined.count(line) == 1 for line in lines)


def test_a_single_huge_line_is_cut() -> None:
    pieces = split_long_text("x" * 250, max_chars=100)

    assert [len(p) for p in pieces] == [100, 100, 50]


def test_real_policies_fit_the_model_and_have_several_chunks() -> None:
    for path in sorted(DEFAULT_POLICIES_DIR.glob("*.md")):
        chunks = chunk_markdown(path.name, path.read_text(encoding="utf-8"))

        assert len(chunks) >= 3, path.name
        assert all(len(c.content) <= MAX_CHUNK_CHARS for c in chunks), path.name


def test_pgvector_text_format() -> None:
    assert to_pgvector([1, 2.5, -0.25]) == "[1.0,2.5,-0.25]"
