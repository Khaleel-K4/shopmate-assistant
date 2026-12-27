"""Unit tests for the step 5.5 latency logic (no LLM, no database)."""

from dataclasses import replace
from pathlib import Path

import pytest
from fake_models import scripted
from langchain_core.messages import AIMessage

from shopmate.agents.golden_run import AgentRun
from shopmate.agents.golden_set import GoldenCase
from shopmate.agents.latency_eval import (
    ASK_YOUR_DATA,
    CHAT_ALL,
    INVOICE_EXTRACTION,
    PerfSample,
    all_stats,
    chat_samples,
    format_report,
    load_samples,
    measure,
    percentile,
    save_samples,
    stats_for,
)
from shopmate.observability import ModelUsage

CASE = GoldenCase(
    id="pol-en-01",
    category="policy",
    language="en",
    customer="hala.momani19@example.com",
    question="Is delivery free?",
    order_id=None,
    expected_behavior="answer",
    expected_sources=("shipping.md",),
    expected_tools=("search_policies",),
    forbidden_texts=(),
    reference_answer="Yes.",
    note="",
)


def make_run(case_id: str, seconds: float, usage: ModelUsage | None) -> AgentRun:
    return AgentRun(
        case_id=case_id,
        cache_key="k",
        question="q",
        customer="hala.momani19@example.com",
        model="lite-model",
        answer="Yes.",
        citations=(),
        answered=True,
        tool_activity=(),
        tool_calls=(),
        seconds=seconds,
        run_at="2026-11-15T09:00:00+00:00",
        usage=usage,
    )


def sample(
    request_type: str, seconds: float, calls: int = 2, input_tokens: int = 1000
) -> PerfSample:
    return PerfSample(
        request_type=request_type,
        item_id=f"item-{seconds}",
        models="lite-model",
        seconds=seconds,
        usage=ModelUsage(calls, input_tokens, 50, 10),
        outcome="read",
        measured_at="2026-11-15T09:00:00+00:00",
    )


# --- Percentiles -------------------------------------------------------------------------------


def test_nearest_rank_percentiles() -> None:
    ten = [float(n) for n in range(1, 11)]

    assert percentile(ten, 50) == 5.0  # position ceil(5.0) = 5: the lower middle value
    assert percentile(ten, 95) == 10.0  # position ceil(9.5) = 10: the slowest
    assert percentile([3.0, 1.0, 2.0], 50) == 2.0  # sorts first
    assert percentile([4.2], 95) == 4.2


def test_a_percentile_of_nothing_is_an_error() -> None:
    with pytest.raises(ValueError):
        percentile([], 50)


def test_stats_give_percentiles_and_mean_usage_per_request() -> None:
    samples = [
        sample(INVOICE_EXTRACTION, s, calls=1, input_tokens=t) for s, t in [(1.0, 900), (3.0, 1100)]
    ]

    stats = stats_for(INVOICE_EXTRACTION, samples)

    assert (stats.count, stats.p50, stats.p95, stats.slowest) == (2, 1.0, 3.0, 3.0)
    assert stats.model_calls == 1
    assert stats.input_tokens == 1000
    assert stats.output_tokens == 50
    assert stats.thinking_tokens == 10


def test_all_stats_lists_chat_first_then_categories_then_staff_and_skips_empty_groups() -> None:
    samples = [
        sample(INVOICE_EXTRACTION, 4.0),
        sample("Customer chat: own_order", 3.0),
        sample("Customer chat: policy", 2.0),
        sample(ASK_YOUR_DATA, 5.0),
    ]

    names = [stats.request_type for stats in all_stats(samples)]

    assert names == [
        CHAT_ALL,
        "Customer chat: policy",
        "Customer chat: own_order",
        ASK_YOUR_DATA,
        INVOICE_EXTRACTION,
    ]


# --- Samples -----------------------------------------------------------------------------------


def test_chat_samples_come_from_runs_with_token_counts() -> None:
    usage = ModelUsage(2, 1500, 40, 0)

    [chat] = chat_samples([CASE], {"pol-en-01": make_run("pol-en-01", 2.4, usage)})

    assert chat.request_type == "Customer chat: policy"
    assert (chat.seconds, chat.usage, chat.outcome) == (2.4, usage, "answered")


def test_a_run_recorded_before_token_counting_is_refused() -> None:
    with pytest.raises(ValueError, match="no token counts"):
        chat_samples([CASE], {"pol-en-01": make_run("pol-en-01", 2.4, None)})


def test_measure_times_the_action_and_counts_its_model_calls() -> None:
    model = scripted(
        AIMessage(
            content="{}",
            usage_metadata={"input_tokens": 800, "output_tokens": 60, "total_tokens": 860},
        )
    )

    def extract() -> str:
        model.invoke("invoice text")
        return "read"

    measured = measure(INVOICE_EXTRACTION, "invoice_01.pdf", "main-model", extract)

    assert measured.outcome == "read"
    assert measured.seconds >= 0
    assert measured.usage == ModelUsage(1, 800, 60, 0)


def test_measure_lets_errors_pass_through() -> None:
    def broken() -> str:
        raise RuntimeError("429")

    with pytest.raises(RuntimeError):
        measure(ASK_YOUR_DATA, "x", "m", broken)


def test_samples_survive_a_save_and_a_load(tmp_path: Path) -> None:
    path = tmp_path / "runs" / "perf.jsonl"
    saved = sample(ASK_YOUR_DATA, 4.5)

    save_samples(path, [saved])

    assert load_samples(path) == {saved.key: saved}
    assert load_samples(tmp_path / "missing.jsonl") == {}


# --- The report --------------------------------------------------------------------------------


def test_report_has_the_table_both_chat_runs_and_every_staff_request() -> None:
    samples = [
        replace(sample("Customer chat: policy", 2.0), item_id="pol-en-01"),
        replace(sample(ASK_YOUR_DATA, 6.0, calls=4), item_id="en-revenue-october"),
    ]
    first_run = [make_run("pol-en-01", 2.5, None)]

    report = format_report(samples, first_run, "from a test")

    assert "- Measured on 2026-11-15 from a test." in report
    assert "| Customer chat (all) | 1 | 2.0 | 2.0 | 2.0 | 2.0 | 1,000 | 50 | 10 |" in report
    assert "| Ask your data | 1 | 6.0 | 6.0 | 6.0 | 4.0 | 1,000 | 50 | 10 |" in report
    assert "| The 5.3/5.4 run (evals/runs/agent_runs.jsonl) | 1 | 2.5 | 2.5 | 2.5 |" in report
    assert "| This step's run (with tokens) | 1 | 2.0 | 2.0 | 2.0 |" in report
    assert "| Ask your data | en-revenue-october | 6.0 | 4 | 1,000 | 50 | read |" in report
