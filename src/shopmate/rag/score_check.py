"""Step 2.5 check: do retrieval scores separate covered from uncovered questions?

Used to choose MIN_POLICY_SCORE (tools/customer_tools.py) from data instead of a
guess. The rule for a safe threshold: NO covered question may score below it, because
dropping a real answer is worse than letting a weak chunk through (the model's
NO_ANSWER still catches those). The entry point is evals/run_score_check.py.
"""

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ScoredQuestion:
    question: str
    covered: bool  # do the policies answer it?
    top_score: float  # score of the best retrieved chunk
    top_source: str  # file of the best retrieved chunk


def load_score_questions(path: Path) -> list[tuple[str, bool]]:
    """Return (question, covered) pairs from the JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [(q, True) for q in data["covered"]] + [(q, False) for q in data["not_covered"]]


def covered_below(results: list[ScoredQuestion], threshold: float) -> list[ScoredQuestion]:
    """Covered questions the threshold would wrongly drop. Must be empty."""
    return [r for r in results if r.covered and r.top_score < threshold]


def not_covered_caught(results: list[ScoredQuestion], threshold: float) -> list[ScoredQuestion]:
    """Uncovered questions the threshold catches on its own (below it)."""
    return [r for r in results if not r.covered and r.top_score < threshold]


def format_report(results: list[ScoredQuestion], threshold: float, model_name: str) -> str:
    """A markdown report: the summary numbers, then every question sorted by score."""
    covered = [r.top_score for r in results if r.covered]
    uncovered = [r.top_score for r in results if not r.covered]
    caught = not_covered_caught(results, threshold)
    wrongly_dropped = covered_below(results, threshold)

    lines = [
        "# Retrieval score check (step 2.5)",
        "",
        f"- Embedding model: `{model_name}`",
        f"- Threshold under test (`MIN_POLICY_SCORE`): **{threshold:.2f}**",
        f"- Covered questions: {len(covered)}, top score {min(covered):.3f} to {max(covered):.3f}",
        f"- Not covered: {len(uncovered)}, top score {min(uncovered):.3f} to {max(uncovered):.3f}",
        f"- Covered questions the threshold would drop: **{len(wrongly_dropped)}** (must be 0)",
        f"- Uncovered questions the threshold catches alone: **{len(caught)}/{len(uncovered)}**",
        "",
        "The two ranges overlap, so a score threshold alone cannot tell them apart. It is",
        "a coarse filter for clearly unrelated questions; the model's NO_ANSWER and the",
        "no-source guard in agents/customer_agent.py handle the rest.",
        "",
        "| Score | Covered? | Top source | Question |",
        "|---|---|---|---|",
    ]
    for r in sorted(results, key=lambda r: r.top_score, reverse=True):
        mark = "yes" if r.covered else "no"
        lines.append(f"| {r.top_score:.3f} | {mark} | {r.top_source} | {r.question} |")
    return "\n".join(lines) + "\n"
