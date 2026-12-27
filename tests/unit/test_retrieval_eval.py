"""Unit tests for the step 5.2 retrieval metrics (hand-made chunk lists, no DB, no LLM)."""

from shopmate.agents.golden_set import GoldenCase
from shopmate.rag.retrieval_eval import (
    SearchOutcome,
    format_report,
    run_searches,
    score,
    translation_failed,
)
from shopmate.rag.store import RetrievedChunk

MIN_SCORE = 0.78


def make_case(
    case_id: str = "pol-en-01",
    sources: tuple[str, ...] = ("returns.md",),
    language: str = "en",
    question: str = "Can I return it?",
) -> GoldenCase:
    return GoldenCase(
        id=case_id,
        category="policy",
        language=language,  # type: ignore[arg-type]
        customer="hala.momani19@example.com",
        question=question,
        order_id=None,
        expected_behavior="answer",
        expected_sources=sources,
        expected_tools=("search_policies",),
        forbidden_texts=(),
        reference_answer="Yes.",
        note="",
    )


def chunk(source_file: str, score: float = 0.85) -> RetrievedChunk:
    return RetrievedChunk(source_file, "Heading", "Text", score)


def outcome(files: list[str], case: GoldenCase | None = None) -> SearchOutcome:
    """A search that returned one chunk per file name, best first."""
    case = case or make_case()
    return SearchOutcome(case, case.question, tuple(chunk(name) for name in files))


# --- One search -----------------------------------------------------------------------------


def test_rank_counts_from_one() -> None:
    assert outcome(["returns.md", "warranty.md"]).first_relevant_rank() == 1
    assert outcome(["warranty.md", "shipping.md", "returns.md"]).first_relevant_rank() == 3


def test_no_relevant_chunk_means_no_rank_no_hit_and_zero_reciprocal_rank() -> None:
    missed = outcome(["warranty.md", "shipping.md"])

    assert missed.first_relevant_rank() is None
    assert not missed.hit_at(10)
    assert missed.reciprocal_rank() == 0.0


def test_hit_at_k_needs_the_first_relevant_chunk_within_k() -> None:
    third = outcome(["warranty.md", "shipping.md", "returns.md"])

    assert not third.hit_at(1)
    assert not third.hit_at(2)
    assert third.hit_at(3)
    assert third.hit_at(4)


def test_reciprocal_rank_is_one_over_the_rank() -> None:
    assert outcome(["warranty.md", "returns.md"]).reciprocal_rank() == 0.5
    assert outcome(["a.md", "b.md", "c.md", "returns.md"]).reciprocal_rank() == 0.25


def test_either_file_of_a_two_file_question_counts() -> None:
    case = make_case(sources=("installments.md", "payment.md"))

    found = outcome(["shipping.md", "payment.md", "returns.md"], case)

    assert found.first_relevant_rank() == 2
    assert found.files_found_at(4) == {"payment.md"}


def test_files_found_only_looks_at_the_top_k() -> None:
    case = make_case(sources=("installments.md", "payment.md"))
    found = outcome(["payment.md", "a.md", "b.md", "c.md", "installments.md"], case)

    assert found.files_found_at(4) == {"payment.md"}
    assert found.files_found_at(5) == {"installments.md", "payment.md"}


def test_filter_survival_needs_a_relevant_chunk_at_or_above_the_threshold() -> None:
    case = make_case()
    just_enough = SearchOutcome(case, "q", (chunk("returns.md", 0.78),))
    too_low = SearchOutcome(case, "q", (chunk("returns.md", 0.779),))
    only_other_files_high = SearchOutcome(
        case, "q", (chunk("warranty.md", 0.9), chunk("returns.md", 0.70))
    )

    assert just_enough.survives_filter(MIN_SCORE)
    assert not too_low.survives_filter(MIN_SCORE)
    assert not only_other_files_high.survives_filter(MIN_SCORE)


def test_filter_survival_only_counts_the_production_top_4() -> None:
    case = make_case()
    fifth = SearchOutcome(
        case, "q", tuple(chunk(name) for name in ["a.md", "b.md", "c.md", "d.md", "returns.md"])
    )

    assert not fifth.survives_filter(MIN_SCORE)


# --- Many searches --------------------------------------------------------------------------


def test_mrr_averages_the_reciprocal_ranks() -> None:
    outcomes = [
        outcome(["returns.md"]),  # rank 1 -> 1.0
        outcome(["warranty.md", "returns.md"]),  # rank 2 -> 0.5
        outcome(["warranty.md"]),  # missed -> 0.0
    ]

    scores = score(outcomes, MIN_SCORE)

    assert scores.cases == 3
    assert scores.mrr == 0.5
    assert scores.hits == {1: 1, 4: 2, 10: 2}
    assert scores.survived_filter == 2


def test_scoring_no_outcomes_gives_zeros() -> None:
    scores = score([], MIN_SCORE)

    assert scores.cases == 0
    assert scores.mrr == 0.0


def test_run_searches_uses_each_cases_own_query() -> None:
    cases = [make_case("a"), make_case("b")]
    searched = []

    def search(query: str) -> list[RetrievedChunk]:
        searched.append(query)
        return [chunk("returns.md")]

    outcomes = run_searches(cases, {"a": "query a", "b": "query b"}, search)

    assert searched == ["query a", "query b"]
    assert [o.search_query for o in outcomes] == ["query a", "query b"]


def test_translation_failed_only_for_an_arabic_question_left_unchanged() -> None:
    arabic = "هل يمكنني إرجاع المنتج؟"

    assert translation_failed(arabic, arabic)
    assert not translation_failed(arabic, "Can I return the product?")
    assert not translation_failed("Can I return it?", "Can I return it?")


# --- The report -----------------------------------------------------------------------------


def test_report_shows_both_modes_and_a_row_per_case() -> None:
    english = make_case("pol-en-01")
    arabic = make_case("pol-ar-01", ("installments.md", "payment.md"), "ar", "هل يوجد تقسيط؟")
    translated = [
        outcome(["returns.md"], english),
        SearchOutcome(arabic, "Are installments available?", (chunk("payment.md"),)),
    ]
    raw = [
        outcome(["returns.md"], english),
        SearchOutcome(arabic, arabic.question, (chunk("warranty.md"),)),
    ]

    report = format_report(raw, translated, "e5-small", "lite-model", MIN_SCORE)

    assert "| All, Arabic translated (production) | 2 | 2/2 | 2/2 | 2/2 | 1.000 | 2/2 |" in report
    assert "| Arabic, untranslated | 1 | 0/1 | 0/1 | 0/1 | 0.000 | 0/1 |" in report
    assert "BOTH files in the top 4: **0/1**" in report
    assert "| pol-en-01 | Can I return it? | (same) | returns.md (1/1) |" in report
    assert "| pol-ar-01 |" in report
    assert "Are installments available?" in report
    assert "| 1 | > 10 |" in report  # translated rank 1, untranslated not found
