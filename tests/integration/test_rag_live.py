"""End-to-end RAG test: real database, real embedding model, real Gemini.

Opt-in: uv run pytest -m llm   (needs the DB migrated + policies ingested)
Marked `llm` only, not also `integration`/`model`: otherwise every opt-in run would
spend free-tier requests (the main model allows only ~20 per day).
"""

import pytest

from shopmate.rag.pipeline import answer_policy_question

pytestmark = pytest.mark.llm


def test_english_question_is_answered_with_a_citation() -> None:
    result = answer_policy_question("How many days do I have to return a product?")

    assert result.answered
    assert "returns.md" in result.citations
    assert "14" in result.answer


def test_arabic_question_gets_an_arabic_answer() -> None:
    result = answer_policy_question("هل التوصيل مجاني؟")

    assert result.answered
    assert "shipping.md" in result.citations
    assert any("؀" <= char <= "ۿ" for char in result.answer)


def test_question_outside_the_policies_gets_the_fallback() -> None:
    result = answer_policy_question("What is the best football team in Europe?")

    assert not result.answered
    assert result.citations == []
