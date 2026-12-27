"""Step 4.6 eval: does the REAL lite model route staff messages correctly?

Each labelled message from evals/staff_routing_set.json goes through classify_message
(the same function the router graph uses), one model call each. Only the route is
checked; nothing runs after it (no SQL, no database). Target: at least MIN_ACCURACY
(18/20). An unreadable reply counts as WRONG here, even though the router graph would
send it to FALLBACK_ROUTE: the eval measures the model's choice, not the fallback.

The entry point is evals/run_routing_check.py; this module holds the logic so it can be
unit tested with a scripted model.
"""

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from shopmate.agents.staff_router import ROUTES, Route, classify_message

# Roadmap 4.6: at least 18 of 20 routed correctly.
MIN_ACCURACY = 0.9


@dataclass(frozen=True)
class RoutingExample:
    id: str
    language: str  # "en" or "ar"
    message: str
    expected: Route
    note: str  # why the label is what it is (hard cases), else ""


@dataclass(frozen=True)
class RoutingResult:
    example: RoutingExample
    chosen: Route | None  # None = the model's reply couldn't be read

    @property
    def correct(self) -> bool:
        return self.chosen == self.example.expected


def load_examples(path: Path) -> list[RoutingExample]:
    """Read the labelled messages from JSON. A label that isn't a route is an error."""
    data = json.loads(path.read_text(encoding="utf-8"))
    examples = []
    for item in data["examples"]:
        expected = item["expected_route"]
        if expected not in ROUTES:
            raise ValueError(f"{item['id']}: unknown route {expected!r} (routes: {ROUTES})")
        examples.append(
            RoutingExample(
                id=item["id"],
                language=item["language"],
                message=item["message"],
                expected=expected,
                note=item.get("note", ""),
            )
        )
    return examples


def check_example(example: RoutingExample, router_model: BaseChatModel) -> RoutingResult:
    """Route one labelled message (one model call). ModelUnavailableError passes through."""
    return RoutingResult(example, classify_message(example.message, router_model))


def meets_target(results: list[RoutingResult]) -> bool:
    """True if at least MIN_ACCURACY of the messages were routed correctly."""
    correct = sum(1 for result in results if result.correct)
    return correct >= MIN_ACCURACY * len(results)


def format_report(results: list[RoutingResult], model_name: str) -> str:
    """A markdown report: the score, a confusion matrix, then one row per message."""
    correct = sum(1 for result in results if result.correct)
    target = "met" if meets_target(results) else "NOT met"
    lines = [
        "# Staff router check (step 4.6)",
        "",
        f"- Model: `{model_name}`",
        f"- Routed correctly: **{correct}/{len(results)}** "
        f"(target: at least {MIN_ACCURACY:.0%}, {target})",
        "- One model call per message; only the route is checked, nothing runs after it.",
        "- None of these messages are in the router prompt (tests/unit/test_staff_router.py).",
        "- An unreadable reply counts as wrong here (in the app it would fall back to",
        "  data_question).",
        "",
        "## Confusion matrix (rows: expected route, columns: chosen route)",
        "",
        *confusion_matrix(results),
        "",
        "## Every message",
        "",
        "| Id | Lang | Expected | Chosen | Result | Message |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        result = "ok" if r.correct else "WRONG"
        lines.append(
            f"| {r.example.id} | {r.example.language} | {r.example.expected} | "
            f"{chosen_label(r.chosen)} | {result} | {table_cell(r.example.message)} |"
        )
    return "\n".join(lines) + "\n"


def confusion_matrix(results: list[RoutingResult]) -> list[str]:
    """Markdown table lines: how often each expected route got each chosen route.

    The diagonal is the correct choices; any other cell shows a specific mix-up, e.g.
    invoice questions sent to invoice_task instead of data_question.
    """
    counts = Counter((r.example.expected, r.chosen) for r in results)
    columns: list[Route | None] = [*ROUTES, None]
    lines = [
        "| Expected \\ Chosen | " + " | ".join(chosen_label(c) for c in columns) + " |",
        "|---" * (len(columns) + 1) + "|",
    ]
    for expected in ROUTES:
        cells = [str(counts[(expected, chosen)]) for chosen in columns]
        lines.append(f"| {expected} | " + " | ".join(cells) + " |")
    return lines


def chosen_label(chosen: Route | None) -> str:
    return "unreadable reply" if chosen is None else chosen


def table_cell(text: str) -> str:
    """One line, no pipes: safe inside a markdown table cell."""
    return " ".join(text.split()).replace("|", "/")
