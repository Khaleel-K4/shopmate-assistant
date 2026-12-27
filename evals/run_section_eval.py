"""Compare the same policy chunks with and without their title and section heading.

Run with uv run python evals/run_section_eval.py. Only the local E5 model is needed.
"""

import json
from pathlib import Path

from shopmate.rag.chunking import Chunk, chunk_markdown
from shopmate.rag.embeddings import load_embeddings
from shopmate.rag.ingest import DEFAULT_POLICIES_DIR
from shopmate.rag.retriever import DEFAULT_TOP_K

HERE = Path(__file__).resolve().parent
MODEL = "intfloat/multilingual-e5-small"


def target_rank(chunks: list[Chunk], scores: list[float], file: str, heading: str) -> int:
    ranked = sorted(zip(scores, chunks, strict=True), key=lambda pair: pair[0], reverse=True)
    for rank, (_, chunk) in enumerate(ranked, start=1):
        if (chunk.source_file, chunk.heading) == (file, heading):
            return rank
    raise ValueError(f"Missing policy section {file} / {heading}")


def main() -> None:
    cases = [
        json.loads(line)
        for line in (HERE / "section_questions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    chunks = [
        chunk
        for path in sorted(DEFAULT_POLICIES_DIR.glob("*.md"))
        for chunk in chunk_markdown(path.name, path.read_text(encoding="utf-8"))
    ]
    model = load_embeddings(MODEL)
    passages = {
        "Body only": model.embed_documents([c.content.split("\n", 1)[1] for c in chunks]),
        "Title + heading + body": model.embed_documents([c.content for c in chunks]),
    }
    lines = [
        "# Does including policy headings improve retrieval?",
        "",
        f"Each of the {len(cases)} policy questions has an English and a Modern Standard Arabic "
        f"version. Both search the same {len(chunks)} English passages with `{MODEL}`.",
        "A hit requires the expected file and heading. Lower ranks are better.",
        "",
        "This small offline comparison isolates the heading prefix. It skips translation, "
        "agent rewriting and the score filter, so it measures raw ranking only.",
        "",
        f"| Query | Passage | Hit@1 | Hit@{DEFAULT_TOP_K} |",
        "|---|---|---:|---:|",
    ]
    details = [
        "",
        "## Rank of the expected section",
        "",
        "| Question | Target | Body only | With headings |",
        "|---|---|---:|---:|",
    ]
    for lang, label in [("en", "English"), ("ar", "Arabic")]:
        ranks: dict[str, list[int]] = {name: [] for name in passages}
        for case in cases:
            query = model.embed_query(case[lang])
            for name, vectors in passages.items():
                # E5 normalizes both vectors, so their dot product is cosine similarity.
                scores = [sum(a * b for a, b in zip(query, v, strict=True)) for v in vectors]
                ranks[name].append(target_rank(chunks, scores, case["file"], case["heading"]))
            details.append(
                f"| {case[lang]} | {case['file']} / {case['heading']} | "
                + " | ".join(str(values[-1]) for values in ranks.values())
                + " |"
            )
        for name, values in ranks.items():
            hits = sum(rank <= DEFAULT_TOP_K for rank in values)
            lines.append(
                f"| {label} | {name} | {values.count(1)}/{len(cases)} | {hits}/{len(cases)} |"
            )
    report = HERE / "reports" / "section_retrieval.md"
    report.write_text("\n".join(lines + details) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
