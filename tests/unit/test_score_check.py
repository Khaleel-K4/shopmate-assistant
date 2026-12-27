"""Unit tests for the step 2.5 score check logic (no DB, no model)."""

from pathlib import Path

from shopmate.rag.score_check import (
    ScoredQuestion,
    covered_below,
    format_report,
    load_score_questions,
    not_covered_caught,
)

RESULTS = [
    ScoredQuestion("Is delivery free?", True, 0.894, "shipping.md"),
    ScoredQuestion("Branch hours?", True, 0.812, "branches.md"),
    ScoredQuestion("Gift cards?", False, 0.816, "payment.md"),
    ScoredQuestion("Capital of France?", False, 0.744, "privacy.md"),
]


def test_threshold_below_all_covered_drops_nothing() -> None:
    assert covered_below(RESULTS, 0.78) == []


def test_threshold_too_high_drops_a_covered_question() -> None:
    assert [r.question for r in covered_below(RESULTS, 0.82)] == ["Branch hours?"]


def test_uncovered_questions_below_the_threshold_are_caught() -> None:
    assert [r.question for r in not_covered_caught(RESULTS, 0.78)] == ["Capital of France?"]


def test_report_has_the_summary_and_every_question_sorted() -> None:
    report = format_report(RESULTS, 0.78, "test-model")

    assert "drop: **0** (must be 0)" in report
    assert "catches alone: **1/2**" in report
    rows = [line for line in report.splitlines() if line.startswith("| 0.")]
    assert [row.split(" | ")[0] for row in rows] == ["| 0.894", "| 0.816", "| 0.812", "| 0.744"]


def test_the_real_question_file_loads() -> None:
    path = Path(__file__).resolve().parents[2] / "evals" / "score_questions.json"
    questions = load_score_questions(path)

    assert any(covered for _, covered in questions)
    assert any(not covered for _, covered in questions)
