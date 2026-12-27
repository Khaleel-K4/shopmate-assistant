"""Step 2.5 check: retrieval scores of covered vs. uncovered questions.

Usage (from the repository root, after scripts/ingest_policies.py):
    uv run python evals/run_score_check.py

No LLM calls (the questions are English). Prints the summary and writes
evals/reports/score_threshold.md. Exits with code 1 if MIN_POLICY_SCORE would drop
a question the policies DO cover.
"""

import sys
from pathlib import Path

from shopmate.config import get_settings
from shopmate.db.connection import get_connection
from shopmate.rag.embeddings import get_embeddings
from shopmate.rag.retriever import retrieve
from shopmate.rag.score_check import (
    ScoredQuestion,
    covered_below,
    format_report,
    load_score_questions,
)
from shopmate.tools.customer_tools import MIN_POLICY_SCORE

EVALS_DIR = Path(__file__).resolve().parent
QUESTIONS_FILE = EVALS_DIR / "score_questions.json"
REPORT_FILE = EVALS_DIR / "reports" / "score_threshold.md"


def main() -> int:
    """Score every question, save the report. Returns the process exit code."""
    sys.stdout.reconfigure(encoding="utf-8")
    embeddings = get_embeddings()
    results: list[ScoredQuestion] = []
    with get_connection() as conn:
        for question, covered in load_score_questions(QUESTIONS_FILE):
            best = retrieve(conn, embeddings, question, k=1)[0]
            results.append(ScoredQuestion(question, covered, best.score, best.source_file))

    report = format_report(results, MIN_POLICY_SCORE, get_settings().embedding_model)
    REPORT_FILE.write_text(report, encoding="utf-8")
    print(report.split("| Score")[0].strip())
    print(f"\nReport written to {REPORT_FILE}")

    dropped = covered_below(results, MIN_POLICY_SCORE)
    return 1 if dropped else 0


if __name__ == "__main__":
    sys.exit(main())
