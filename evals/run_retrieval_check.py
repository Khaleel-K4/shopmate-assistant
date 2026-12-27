"""Step 1.7 check: hit rate@4 on the golden questions in retrieval_questions.json.

Usage (from the repository root, after scripts/ingest_policies.py):
    uv run python evals/run_retrieval_check.py                    # like production
    uv run python evals/run_retrieval_check.py --no-translation   # baseline, for comparison

Arabic questions are translated to English first, exactly like the real pipeline does;
that uses one lite-model call per Arabic question. --no-translation searches with the
raw question (no LLM calls), which shows what the translation step adds.

Prints the result and writes evals/reports/retrieval_check.md (or
retrieval_check_no_translation.md). Exits with code 1 below the required 80%.
"""

import argparse
import sys
from pathlib import Path

from shopmate.config import get_settings
from shopmate.db.connection import get_connection
from shopmate.llm import get_chat_model
from shopmate.rag.embeddings import get_embeddings
from shopmate.rag.query_translation import to_english_search_query
from shopmate.rag.retrieval_check import (
    REQUIRED_HIT_RATE,
    format_report,
    hit_rate,
    load_questions,
    run_check,
)
from shopmate.rag.retriever import DEFAULT_TOP_K, retrieve

EVALS_DIR = Path(__file__).resolve().parent
QUESTIONS_FILE = EVALS_DIR / "retrieval_questions.json"
REPORTS_DIR = EVALS_DIR / "reports"


def main() -> int:
    """Run the check, print and save the report. Returns the process exit code."""
    parser = argparse.ArgumentParser(description="Retrieval hit rate on golden questions.")
    parser.add_argument(
        "--no-translation", action="store_true", help="search Arabic questions untranslated"
    )
    args = parser.parse_args()

    settings = get_settings()
    questions = load_questions(QUESTIONS_FILE)
    embeddings = get_embeddings()

    if args.no_translation:
        translation = "off (`--no-translation` baseline)"
        report_file = REPORTS_DIR / "retrieval_check_no_translation.md"

        def rewrite(question: str) -> str:
            return question
    else:
        translation = f"on (`{settings.model_label('lite')}`)"
        report_file = REPORTS_DIR / "retrieval_check.md"
        translation_model = get_chat_model("lite")

        def rewrite(question: str) -> str:
            return to_english_search_query(question, translation_model)

    with get_connection() as conn:
        results = run_check(
            questions,
            search=lambda query: retrieve(conn, embeddings, query, DEFAULT_TOP_K),
            rewrite=rewrite,
        )

    report = format_report(results, DEFAULT_TOP_K, settings.embedding_model, translation)
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(report, encoding="utf-8")

    rate = hit_rate(results)
    hits = sum(result.hit for result in results)
    print(f"Translation: {translation}")
    print(f"Hit rate@{DEFAULT_TOP_K}: {hits}/{len(results)} ({rate:.0%})")
    for result in results:
        if not result.hit:
            got = [chunk.source_file for chunk in result.retrieved]
            expected = result.item.expected_source
            print(f"  MISS: {result.item.question!r} expected {expected}, got {got}")
    print(f"Report written to {report_file.relative_to(EVALS_DIR.parent)}")
    return 0 if rate >= REQUIRED_HIT_RATE else 1


if __name__ == "__main__":
    sys.exit(main())
