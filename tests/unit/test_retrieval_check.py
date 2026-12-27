"""Unit tests for the hit-rate logic, with a fake search function (no DB, no model)."""

from pathlib import Path

from shopmate.rag.retrieval_check import (
    RetrievalQuestion,
    format_report,
    hit_rate,
    load_questions,
    run_check,
)
from shopmate.rag.store import RetrievedChunk

QUESTIONS_FILE = Path(__file__).resolve().parents[2] / "evals" / "retrieval_questions.json"


def chunk(source_file: str) -> RetrievedChunk:
    return RetrievedChunk(source_file, "Some heading", "Some text", 0.8)


def test_hit_when_expected_file_is_anywhere_in_the_top_k() -> None:
    questions = [
        RetrievalQuestion("q1", "en", "returns.md"),
        RetrievalQuestion("q2", "en", "warranty.md"),
    ]
    fake_results = {
        "q1": [chunk("shipping.md"), chunk("returns.md")],  # hit at rank 2
        "q2": [chunk("returns.md"), chunk("payment.md")],  # miss
    }

    results = run_check(questions, lambda question: fake_results[question])

    assert [result.hit for result in results] == [True, False]
    assert hit_rate(results) == 0.5


def test_hit_rate_of_nothing_is_zero() -> None:
    assert hit_rate([]) == 0.0


def test_report_shows_score_and_misses() -> None:
    results = run_check(
        [RetrievalQuestion("Where is my order?", "en", "shipping.md")],
        lambda question: [chunk("payment.md")],
    )

    report = format_report(results, k=4, model_name="test-model", translation="off")

    assert "Hit rate@4: **0/1**" in report
    assert "payment.md (0.800)" in report
    assert "**no**" in report


def test_golden_questions_file_is_balanced_and_valid() -> None:
    questions = load_questions(QUESTIONS_FILE)
    policy_files = {p.name for p in (QUESTIONS_FILE.parents[1] / "data" / "policies").glob("*.md")}

    assert len(questions) >= 10
    assert sum(q.language == "en" for q in questions) >= 5
    assert sum(q.language == "ar" for q in questions) >= 5
    assert all(q.expected_source in policy_files for q in questions)


def test_rewrite_is_applied_before_search_and_recorded() -> None:
    searched: list[str] = []

    def search(query: str) -> list[RetrievedChunk]:
        searched.append(query)
        return [chunk("warranty.md")]

    results = run_check(
        [RetrievalQuestion("كفالة التلفزيون؟", "ar", "warranty.md")],
        search,
        rewrite=lambda question: "TV warranty?",
    )

    assert searched == ["TV warranty?"]
    assert results[0].search_query == "TV warranty?"
    assert "| TV warranty? |" in format_report(results, 4, "m", "on")
