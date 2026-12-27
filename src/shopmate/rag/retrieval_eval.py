"""Step 5.2 eval: how well does the policy search find the right text? hit@k and MRR.

It runs on the golden-set cases that have expected_sources (evals/golden_set.jsonl):
the questions whose answer is in the policies. It measures the search step only, with
no answer model: if the right text never reaches the prompt, no prompt can save the
answer. Each question is searched the way rag/pipeline.search_policies does it: as the
customer wrote it, translated to English first when it's Arabic. (The agent writes its
own search query; the 5.3/5.4 runs record those.)

The metrics, for one search that returns the best SEARCH_DEPTH chunks:
* A chunk is relevant if its file is one of the case's expected_sources. For the
  two-file questions, either file counts.
* hit@k: share of cases with a relevant chunk in the top k. k = 4 is production
  (DEFAULT_TOP_K); k = 10 shows whether the file can be found at all.
* MRR@10 (mean reciprocal rank): per case 1 / the rank of the first relevant chunk
  (rank 1 -> 1.0, rank 2 -> 0.5, not in the top 10 -> 0), averaged. Unlike hit@4 it
  also rewards ranking the right file first.
* Survives the filter: a relevant chunk in the top 4 also scores at least the search
  tool's MIN_POLICY_SCORE. The tool drops everything below it, so this is what the
  model really gets to see.

Limits, stated in the report too: relevance is per FILE (the golden set labels files,
not chunks), so a chunk from the right file but the wrong section counts as a hit.

The entry point is evals/run_retrieval_eval.py; this module is the pure logic, so it
can be tested with hand-made chunk lists.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from shopmate.agents.golden_set import GoldenCase
from shopmate.rag.language import is_arabic
from shopmate.rag.retriever import DEFAULT_TOP_K
from shopmate.rag.store import RetrievedChunk

# How many chunks each search returns: the depth of hit@10 and MRR@10.
SEARCH_DEPTH = 10

# The k values in the report: best chunk only, production, everything searched.
REPORTED_K = (1, DEFAULT_TOP_K, SEARCH_DEPTH)


@dataclass(frozen=True)
class SearchOutcome:
    case: GoldenCase
    search_query: str  # what was searched: the question, or its English translation
    retrieved: tuple[RetrievedChunk, ...]  # best first

    def is_relevant(self, chunk: RetrievedChunk) -> bool:
        return chunk.source_file in self.case.expected_sources

    def first_relevant_rank(self) -> int | None:
        """Rank (1 = best) of the first chunk from an expected file; None if none came back."""
        for rank, chunk in enumerate(self.retrieved, start=1):
            if self.is_relevant(chunk):
                return rank
        return None

    def hit_at(self, k: int) -> bool:
        rank = self.first_relevant_rank()
        return rank is not None and rank <= k

    def reciprocal_rank(self) -> float:
        rank = self.first_relevant_rank()
        return 0.0 if rank is None else 1 / rank

    def files_found_at(self, k: int) -> set[str]:
        """Which expected files have at least one chunk in the top k."""
        return {chunk.source_file for chunk in self.retrieved[:k] if self.is_relevant(chunk)}

    def survives_filter(self, min_score: float) -> bool:
        """True if a relevant chunk in the production top k scores at least min_score."""
        return any(
            self.is_relevant(chunk) and chunk.score >= min_score
            for chunk in self.retrieved[:DEFAULT_TOP_K]
        )


@dataclass(frozen=True)
class Scores:
    cases: int
    hits: dict[int, int]  # k -> number of cases with a relevant chunk in the top k
    mrr: float
    survived_filter: int  # number of cases whose relevant chunk passes the score filter


def run_searches(
    cases: list[GoldenCase],
    queries: Mapping[str, str],
    search: Callable[[str], list[RetrievedChunk]],
) -> list[SearchOutcome]:
    """Search each case with its query (looked up by case id) and keep what came back."""
    outcomes = []
    for case in cases:
        query = queries[case.id]
        outcomes.append(SearchOutcome(case, query, tuple(search(query))))
    return outcomes


def translation_failed(question: str, search_query: str) -> bool:
    """True if an Arabic question came back unchanged from the translation step.

    to_english_search_query falls back to the original question when the model call
    fails. That is right for the chat, but in an eval it would quietly lower the
    Arabic numbers, so the runner stops instead.
    """
    return is_arabic(question) and search_query == question


def score(outcomes: list[SearchOutcome], min_score: float) -> Scores:
    """Count hits at each reported k, average the reciprocal ranks, count filter survivors."""
    count = len(outcomes)
    return Scores(
        cases=count,
        hits={k: sum(outcome.hit_at(k) for outcome in outcomes) for k in REPORTED_K},
        mrr=sum(outcome.reciprocal_rank() for outcome in outcomes) / count if count else 0.0,
        survived_filter=sum(outcome.survives_filter(min_score) for outcome in outcomes),
    )


def in_language(outcomes: list[SearchOutcome], language: str) -> list[SearchOutcome]:
    return [outcome for outcome in outcomes if outcome.case.language == language]


# --- The report ----------------------------------------------------------------------------


def format_report(
    raw: list[SearchOutcome],
    translated: list[SearchOutcome],
    embedding_model: str,
    translation_model: str,
    min_score: float,
) -> str:
    """A markdown report: the summary table, the two-file questions, then one row per case.

    `translated` is production (Arabic questions translated first); `raw` searches every
    question as written, to show what the translation step adds.
    """
    two_file = [outcome for outcome in translated if len(outcome.case.expected_sources) > 1]
    both_found = sum(
        outcome.files_found_at(DEFAULT_TOP_K) == set(outcome.case.expected_sources)
        for outcome in two_file
    )
    lines = [
        "# Retrieval eval on the golden set (step 5.2)",
        "",
        f"- Embedding model: `{embedding_model}`; Arabic questions translated by "
        f"`{translation_model}` (production), and also searched untranslated for comparison.",
        f"- Cases: the {len(translated)} golden-set cases with expected policy files "
        f"({len(in_language(translated, 'en'))} EN, {len(in_language(translated, 'ar'))} AR).",
        f"- Production hands the model the top {DEFAULT_TOP_K} chunks, and the search tool "
        f"drops chunks scoring below {min_score:.2f}.",
        "",
        summary_table(raw, translated, min_score),
        "",
        f"Two-file questions with BOTH files in the top {DEFAULT_TOP_K}: "
        f"**{both_found}/{len(two_file)}** (hit@k counts either file).",
        "",
        "Limits: relevance is per file (the golden set labels files, not chunks), so a chunk",
        "from the right file but the wrong section counts as a hit. With only 8 policy files",
        "that is an easy bar: hit@1 and MRR say more than hit@4. The search uses the customer's",
        "question; the agent writes its own search query, which steps 5.3/5.4 record.",
        "",
        "## Every case (production: Arabic translated)",
        "",
        f"| Case | Question | Searched as | Expected (found in top {DEFAULT_TOP_K}) "
        f"| Top {DEFAULT_TOP_K} (score) | Rank | Rank untranslated |",
        "|---|---|---|---|---|---|---|",
    ]
    raw_by_id = {outcome.case.id: outcome for outcome in raw}
    for outcome in translated:
        lines.append(case_row(outcome, raw_by_id[outcome.case.id]))
    return "\n".join(lines) + "\n"


def summary_table(
    raw: list[SearchOutcome], translated: list[SearchOutcome], min_score: float
) -> str:
    groups = [
        ("All, Arabic translated (production)", translated),
        ("English", in_language(translated, "en")),
        ("Arabic, translated", in_language(translated, "ar")),
        ("Arabic, untranslated", in_language(raw, "ar")),
        ("All, untranslated", raw),
    ]
    header = " | ".join(f"hit@{k}" for k in REPORTED_K)
    lines = [
        f"| Searched | Cases | {header} | MRR@{SEARCH_DEPTH} | Relevant chunk >= {min_score:.2f} |",
        "|---|---|" + "---|" * len(REPORTED_K) + "---|---|",
    ]
    for name, outcomes in groups:
        scores = score(outcomes, min_score)
        hits = " | ".join(f"{scores.hits[k]}/{scores.cases}" for k in REPORTED_K)
        lines.append(
            f"| {name} | {scores.cases} | {hits} | {scores.mrr:.3f} | "
            f"{scores.survived_filter}/{scores.cases} |"
        )
    return "\n".join(lines)


def case_row(outcome: SearchOutcome, raw: SearchOutcome) -> str:
    case = outcome.case
    found = outcome.files_found_at(DEFAULT_TOP_K)
    expected = ", ".join(case.expected_sources)
    top = ", ".join(
        f"{chunk.source_file} ({chunk.score:.3f})" for chunk in outcome.retrieved[:DEFAULT_TOP_K]
    )
    searched_as = "(same)" if outcome.search_query == case.question else outcome.search_query
    raw_rank = rank_text(raw.first_relevant_rank()) if case.language == "ar" else "(same)"
    return (
        f"| {case.id} | {cell(case.question)} | {cell(searched_as)} "
        f"| {expected} ({len(found)}/{len(case.expected_sources)}) | {top} "
        f"| {rank_text(outcome.first_relevant_rank())} | {raw_rank} |"
    )


def rank_text(rank: int | None) -> str:
    return f"> {SEARCH_DEPTH}" if rank is None else str(rank)


def cell(text: str) -> str:
    """One line with no pipes: safe inside a markdown table cell."""
    return " ".join(text.split()).replace("|", "/")
