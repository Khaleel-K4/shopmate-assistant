"""Split policy markdown files into chunks: the pieces that get embedded and retrieved.

Strategy: one chunk per `##` section. The policies were written so that every section
answers one kind of question on its own ("Return window", "Cash on delivery"), so a
section is a natural unit of meaning. Splitting by a fixed number of characters
instead would cut sentences and tables in half.

Each chunk's text starts with "<document title> > <section heading>". The heading
alone ("Who can pay") is ambiguous; with the title in front ("Installment Plans
Policy > Who can pay") the chunk says what it's about, which helps both the embedding
and the LLM that reads it later.
"""

from dataclasses import dataclass

# Upper limit for one chunk's text. E5 reads at most 512 tokens and silently ignores
# the rest; 1500 characters of English is roughly 350-400 tokens, a safe margin. Every
# current section is far below this, so the limit is a guard for future documents.
MAX_CHUNK_CHARS = 1500

# Name for text that comes before the first `##` heading (the document's intro).
INTRO_HEADING = "Introduction"


@dataclass(frozen=True)
class Chunk:
    source_file: str  # e.g. "returns.md", used as the citation
    heading: str  # the `##` heading the text came from
    chunk_index: int  # 0, 1, 2, ... within the file
    content: str  # the text to embed and to show the LLM


def chunk_markdown(
    source_file: str, markdown: str, max_chars: int = MAX_CHUNK_CHARS
) -> list[Chunk]:
    """Turn one markdown document into its list of chunks, in document order."""
    title, sections = split_into_sections(markdown, default_title=source_file)

    chunks: list[Chunk] = []
    for heading, body in sections:
        label = f"{title} > {heading}\n"
        for piece in split_long_text(body, max_chars - len(label)):
            chunks.append(Chunk(source_file, heading, len(chunks), label + piece))
    return chunks


def split_into_sections(markdown: str, default_title: str) -> tuple[str, list[tuple[str, str]]]:
    """Return the `#` title and a list of (`##` heading, section text) pairs.

    Sections with no text are dropped: an empty chunk could never answer anything.
    """
    title = default_title
    sections: list[tuple[str, str]] = []
    heading = INTRO_HEADING
    lines: list[str] = []

    for line in markdown.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
        elif line.startswith("## "):
            add_section(sections, heading, lines)
            heading = line[3:].strip()
            lines = []
        else:
            lines.append(line)
    add_section(sections, heading, lines)

    return title, sections


def add_section(sections: list[tuple[str, str]], heading: str, lines: list[str]) -> None:
    """Append (heading, text) to `sections` unless the text is empty."""
    text = "\n".join(lines).strip()
    if text:
        sections.append((heading, text))


def split_long_text(text: str, max_chars: int) -> list[str]:
    """Return `text` as one piece, or as several line-aligned pieces if it's too long.

    Lines are packed greedily: keep adding whole lines until the next one wouldn't
    fit. Only a single line longer than `max_chars` is cut mid-line.
    """
    if len(text) <= max_chars:
        return [text]

    pieces: list[str] = []
    current = ""
    for line in text.splitlines():
        while len(line) > max_chars:  # a monster line: cut it into max_chars slices
            if current:
                pieces.append(current)
                current = ""
            pieces.append(line[:max_chars])
            line = line[max_chars:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > max_chars:
            pieces.append(current)
            current = line
        else:
            current = candidate
    if current.strip():
        pieces.append(current)
    return [piece.strip() for piece in pieces if piece.strip()]
