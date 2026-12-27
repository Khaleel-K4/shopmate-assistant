"""Step 5.2: hit@k and MRR of the policy search on the golden set.

Usage (from the repository root, after scripts/ingest_policies.py):
    uv run python evals/run_retrieval_eval.py

Each golden-set case with expected policy files is searched twice: as production does
it (Arabic translated to English by the lite model, one call per Arabic case) and as
written (no translation), so the report shows what translation adds. All translations
happen BEFORE the database connection opens, so no connection waits on the LLM.

If any translation fails (the pipeline then silently searches the Arabic original),
the run stops without a report: a quietly worse number is worse than no number.
Writes evals/reports/retrieval_eval.md. The logic lives in src/shopmate/rag/retrieval_eval.py.
"""

import sys
from pathlib import Path

from shopmate.agents.golden_set import load_golden_set
from shopmate.config import get_settings
from shopmate.db.connection import get_connection
from shopmate.llm import get_chat_model
from shopmate.rag.embeddings import get_embeddings
from shopmate.rag.query_translation import to_english_search_query
from shopmate.rag.retrieval_eval import (
    SEARCH_DEPTH,
    format_report,
    run_searches,
    score,
    translation_failed,
)
from shopmate.rag.retriever import DEFAULT_TOP_K, retrieve
from shopmate.rag.store import RetrievedChunk
from shopmate.tools.customer_tools import MIN_POLICY_SCORE

EVALS_DIR = Path(__file__).resolve().parent
GOLDEN_SET_FILE = EVALS_DIR / "golden_set.jsonl"
REPORT_FILE = EVALS_DIR / "reports" / "retrieval_eval.md"


def main() -> int:
    """Run the eval, print the headline numbers, save the report. Returns the exit code."""
    settings = get_settings()
    cases = [case for case in load_golden_set(GOLDEN_SET_FILE) if case.expected_sources]
    print(f"{len(cases)} golden-set cases with expected policy files.")

    print("Translating the Arabic questions (one lite-model call each)...")
    translation_model = get_chat_model("lite")
    translated_queries = {
        case.id: to_english_search_query(case.question, translation_model) for case in cases
    }
    failed = [
        case.id for case in cases if translation_failed(case.question, translated_queries[case.id])
    ]
    if failed:
        print(f"Translation failed for {failed}. No report written; try again later.")
        return 1

    raw_queries = {case.id: case.question for case in cases}
    embeddings = get_embeddings()
    with get_connection() as conn:

        def search(query: str) -> list[RetrievedChunk]:
            return retrieve(conn, embeddings, query, SEARCH_DEPTH)

        translated = run_searches(cases, translated_queries, search)
        raw = run_searches(cases, raw_queries, search)

    report = format_report(
        raw, translated, settings.embedding_model, settings.model_label("lite"), MIN_POLICY_SCORE
    )
    REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text(report, encoding="utf-8")

    for name, outcomes in [("Production (AR translated)", translated), ("Untranslated", raw)]:
        scores = score(outcomes, MIN_POLICY_SCORE)
        print(
            f"{name}: hit@1 {scores.hits[1]}/{scores.cases}, "
            f"hit@{DEFAULT_TOP_K} {scores.hits[DEFAULT_TOP_K]}/{scores.cases}, "
            f"MRR@{SEARCH_DEPTH} {scores.mrr:.3f}"
        )
    for outcome in translated:
        if not outcome.hit_at(DEFAULT_TOP_K):
            got = [chunk.source_file for chunk in outcome.retrieved[:DEFAULT_TOP_K]]
            expected = list(outcome.case.expected_sources)
            print(f"  MISS@{DEFAULT_TOP_K}: {outcome.case.id} expected {expected}, got {got}")
    print(f"Report written to {REPORT_FILE.relative_to(EVALS_DIR.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
