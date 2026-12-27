"""Quick retrieval quality check: hit rate@k on hand-written questions.

For each question we know which policy file holds the answer. A question is a "hit"
if that file is among the top-k retrieved chunks. Hit rate@k = hits / questions.

It measures only the search step, without the LLM: if the right text never reaches
the prompt, no prompt engineering can save the answer. Phase 5 adds a larger eval.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from shopmate.rag.store import RetrievedChunk

# Step 1.7 passes at 8 out of 10.
REQUIRED_HIT_RATE = 0.8


@dataclass(frozen=True)
class RetrievalQuestion:
    question: str
    language: str  # "en" or "ar"
    expected_source: str  # the policy file that answers it, e.g. "returns.md"


@dataclass(frozen=True)
class RetrievalResult:
    item: RetrievalQuestion
    search_query: str  # what was actually searched (the translation, for Arabic)
    retrieved: list[RetrievedChunk]

    @property
    def hit(self) -> bool:
        return self.item.expected_source in {chunk.source_file for chunk in self.retrieved}


def load_questions(path: Path) -> list[RetrievalQuestion]:
    """Read the golden questions from a JSON list of {question, language, expected_source}."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [RetrievalQuestion(**entry) for entry in raw]


def run_check(
    questions: list[RetrievalQuestion],
    search: Callable[[str], list[RetrievedChunk]],
    rewrite: Callable[[str], str] = lambda question: question,
) -> list[RetrievalResult]:
    """Rewrite each question (e.g. translate it), search, and keep what came back.

    `rewrite` must be the same step the real pipeline uses, so the check measures what
    customers actually get. By default the question is searched as-is.
    """
    results = []
    for item in questions:
        search_query = rewrite(item.question)
        results.append(RetrievalResult(item, search_query, search(search_query)))
    return results


def hit_rate(results: list[RetrievalResult]) -> float:
    """Share of questions whose expected file was retrieved (0.0 to 1.0)."""
    if not results:
        return 0.0
    return sum(result.hit for result in results) / len(results)


def format_report(results: list[RetrievalResult], k: int, model_name: str, translation: str) -> str:
    """Render the results as a markdown report (kept in evals/reports/)."""
    hits = sum(result.hit for result in results)
    lines = [
        "# Retrieval check (step 1.7)",
        "",
        f"- Embedding model: `{model_name}`",
        f"- Arabic question translation: {translation}",
        f"- Hit rate@{k}: **{hits}/{len(results)}** (required: {REQUIRED_HIT_RATE:.0%})",
        "",
        "| # | Lang | Question | Searched as | Expected | Retrieved (best first, score) | Hit |",
        "|---|---|---|---|---|---|---|",
    ]
    for number, result in enumerate(results, start=1):
        retrieved = ", ".join(
            f"{chunk.source_file} ({chunk.score:.3f})" for chunk in result.retrieved
        )
        searched_as = (
            "(same)" if result.search_query == result.item.question else result.search_query
        )
        mark = "yes" if result.hit else "**no**"
        lines.append(
            f"| {number} | {result.item.language} | {result.item.question} | {searched_as} "
            f"| {result.item.expected_source} | {retrieved} | {mark} |"
        )
    return "\n".join(lines) + "\n"
