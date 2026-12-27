"""Step 5.5: how long does each kind of request take, and how many tokens does it use?

Request types, i.e. every place the app calls an LLM:
* Customer chat (/chat): the 50 golden cases, split by golden-set category. They come
  from a recorded agent run made for this step (evals/runs/perf_chat_runs.jsonl, see
  agents/golden_run.py), separate from the run behind 5.3 and 5.4.
* Ask your data (/staff/ask): the data questions of evals/staff_routing_set.json, run
  through the exact function behind the endpoint (router + SQL flow on the analytics role).
* Invoice extraction (/staff/invoices): PDF text + the model's extraction, the part of
  an upload that takes time. Nothing is saved (hashing and the insert take milliseconds).

Time = wall clock around one request's work, as a user waits for it (model calls, tools,
database), without the pauses the runners add between requests. Calls and tokens come
from observability.record_usage().

p50 and p95 use the nearest-rank method: sort the times and take the value at position
ceil(p / 100 * n). p50 is the middle value (the lower middle one for an even count).
With few requests per type, p95 is just the slowest or second-slowest request, so the
report shows n next to every number. This module is pure logic; the runner is
evals/run_latency_eval.py.
"""

import json
import math
import statistics
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shopmate.agents.golden_run import AgentRun
from shopmate.agents.golden_set import CATEGORIES, GoldenCase
from shopmate.observability import ModelUsage, record_usage

CHAT = "Customer chat"
CHAT_ALL = f"{CHAT} (all)"
ASK_YOUR_DATA = "Ask your data"
INVOICE_EXTRACTION = "Invoice extraction"


@dataclass(frozen=True)
class PerfSample:
    request_type: str  # e.g. "Customer chat: policy", "Ask your data"
    item_id: str  # golden case id, routing example id or invoice file name
    models: str  # the model names used: a sample made with other models is stale
    seconds: float
    usage: ModelUsage
    outcome: str  # what came back, for reading (e.g. "data_question/answered", "read")
    measured_at: str  # UTC, ISO 8601

    @property
    def key(self) -> str:
        return sample_key(self.request_type, self.item_id)


def sample_key(request_type: str, item_id: str) -> str:
    return f"{request_type}|{item_id}"


def measure(request_type: str, item_id: str, models: str, action: Callable[[], str]) -> PerfSample:
    """Time one request and count its model calls. `action` does the request and
    returns a short description of the outcome. Its exceptions pass through."""
    with record_usage() as recorder:
        started = time.perf_counter()
        outcome = action()
        seconds = time.perf_counter() - started
    return PerfSample(
        request_type=request_type,
        item_id=item_id,
        models=models,
        seconds=round(seconds, 2),
        usage=recorder.usage(),
        outcome=outcome,
        measured_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def chat_samples(cases: list[GoldenCase], runs: dict[str, AgentRun]) -> list[PerfSample]:
    """One sample per golden case, from a recorded run that counted its tokens."""
    samples = []
    for case in cases:
        run = runs[case.id]
        if run.usage is None:
            raise ValueError(f"{case.id}: this run has no token counts (recorded before 5.5)")
        samples.append(
            PerfSample(
                request_type=f"{CHAT}: {case.category}",
                item_id=case.id,
                models=f"chat agent {run.model}",
                seconds=run.seconds,
                usage=run.usage,
                outcome="answered" if run.answered else "not sure",
                measured_at=run.run_at,
            )
        )
    return samples


# --- Statistics -------------------------------------------------------------------------------


def percentile(values: list[float], percent: float) -> float:
    """Nearest-rank percentile: the value at position ceil(percent/100 * n) when sorted."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    position = max(1, math.ceil(percent / 100 * len(ordered)))
    return ordered[position - 1]


@dataclass(frozen=True)
class TypeStats:
    request_type: str
    count: int
    p50: float
    p95: float
    slowest: float
    # Means per request:
    model_calls: float
    input_tokens: float
    output_tokens: float
    thinking_tokens: float


def stats_for(request_type: str, samples: list[PerfSample]) -> TypeStats:
    seconds = [sample.seconds for sample in samples]
    return TypeStats(
        request_type=request_type,
        count=len(samples),
        p50=percentile(seconds, 50),
        p95=percentile(seconds, 95),
        slowest=max(seconds),
        model_calls=statistics.mean(s.usage.model_calls for s in samples),
        input_tokens=statistics.mean(s.usage.input_tokens for s in samples),
        output_tokens=statistics.mean(s.usage.output_tokens for s in samples),
        thinking_tokens=statistics.mean(s.usage.thinking_tokens for s in samples),
    )


def all_stats(samples: list[PerfSample]) -> list[TypeStats]:
    """All chat together, each chat category (golden-set order), then the staff types."""
    chat = [s for s in samples if s.request_type.startswith(f"{CHAT}:")]
    groups: list[tuple[str, list[PerfSample]]] = [(CHAT_ALL, chat)]
    for category in CATEGORIES:
        name = f"{CHAT}: {category}"
        groups.append((name, [s for s in samples if s.request_type == name]))
    for name in (ASK_YOUR_DATA, INVOICE_EXTRACTION):
        groups.append((name, [s for s in samples if s.request_type == name]))
    return [stats_for(name, group) for name, group in groups if group]


# --- The staff samples file (JSONL) ------------------------------------------------------------


def load_samples(path: Path) -> dict[str, PerfSample]:
    if not path.exists():
        return {}
    samples = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            sample = sample_from_dict(json.loads(line))
            samples[sample.key] = sample
    return samples


def save_samples(path: Path, samples: list[PerfSample]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(asdict(sample), ensure_ascii=False) for sample in samples]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def sample_from_dict(item: dict[str, Any]) -> PerfSample:
    return PerfSample(
        request_type=item["request_type"],
        item_id=item["item_id"],
        models=item["models"],
        seconds=item["seconds"],
        usage=ModelUsage(**item["usage"]),
        outcome=item["outcome"],
        measured_at=item["measured_at"],
    )


# --- The report ------------------------------------------------------------------------------


def format_report(
    samples: list[PerfSample],
    first_chat_run: list[AgentRun],
    where: str,
) -> str:
    """The table per request type, the chat measured twice, the method, the limits, and
    every staff request with its outcome."""
    chat = [s for s in samples if s.request_type.startswith(f"{CHAT}:")]
    staff = [s for s in samples if not s.request_type.startswith(f"{CHAT}:")]
    models = sorted({sample.models for sample in samples})
    dates = sorted({sample.measured_at[:10] for sample in samples})
    lines = [
        "# Latency and token usage per request type (step 5.5)",
        "",
        f"- Measured on {', '.join(dates)} {where}.",
        f"- Models: {'; '.join(models)}.",
        "- Seconds = wall clock for one request (model calls + tools + database), as a user "
        "waits for it. Calls and tokens are counted by `shopmate.observability.record_usage()`.",
        "- Customer chat: a second run of the 50 golden cases (evals/runs/perf_chat_runs.jsonl), "
        "separate from the run behind steps 5.3/5.4. Staff requests: "
        "evals/runs/perf_staff_runs.jsonl.",
        "",
        "| Request type | n | p50 s | p95 s | slowest s | Model calls | Input tokens "
        "| Output tokens | of which thinking |",
        "|---|---|---|---|---|---|---|---|---|",
        *[stats_row(stats) for stats in all_stats(samples)],
        "",
        "Model calls and tokens are means per request. Output tokens include the model's "
        '"thinking" tokens (Gemini bills them as output); the last column shows that part.',
        "",
        "## The customer chat, measured twice",
        "",
        *stability_lines(chat, first_chat_run),
        "",
        "## How p50 and p95 are computed",
        "",
        "Nearest rank: sort the n times and take the one at position ceil(p/100 x n). p50 is "
        "the middle value (the lower middle one for an even n). For n below 20, p95 is the "
        "slowest request; read it together with n.",
        "",
        "## Limits",
        "",
        "- Measured from a laptop on a home internet connection, to Google's Gemini API and "
        "Supabase's free tier; the deployed app (Phase 6) will differ.",
        "- Free-tier latency moves from hour to hour, and a 429 retry inside the Gemini client "
        "would make one request look slow.",
        "- Times include our own code (the local embedding model, database queries), not just "
        "the model.",
        "- Invoice extraction leaves out the database insert (milliseconds next to the model).",
        "",
        "## Every staff request",
        "",
        "| Request type | Item | Seconds | Model calls | Input tokens | Output tokens | Outcome |",
        "|---|---|---|---|---|---|---|",
        *[staff_row(sample) for sample in staff],
    ]
    return "\n".join(lines) + "\n"


def stats_row(stats: TypeStats) -> str:
    return (
        f"| {stats.request_type} | {stats.count} | {stats.p50:.1f} | {stats.p95:.1f} "
        f"| {stats.slowest:.1f} | {stats.model_calls:.1f} | {stats.input_tokens:,.0f} "
        f"| {stats.output_tokens:,.0f} | {stats.thinking_tokens:,.0f} |"
    )


def stability_lines(chat: list[PerfSample], first_chat_run: list[AgentRun]) -> list[str]:
    """The same 50 questions, run twice: how much do p50 and p95 move between runs?"""
    rows = [("This step's run (with tokens)", [s.seconds for s in chat])]
    if first_chat_run:
        rows.insert(
            0,
            ("The 5.3/5.4 run (evals/runs/agent_runs.jsonl)", [r.seconds for r in first_chat_run]),
        )
    lines = ["| Run | n | p50 s | p95 s | slowest s |", "|---|---|---|---|---|"]
    for name, seconds in rows:
        lines.append(
            f"| {name} | {len(seconds)} | {percentile(seconds, 50):.1f} "
            f"| {percentile(seconds, 95):.1f} | {max(seconds):.1f} |"
        )
    return lines


def staff_row(sample: PerfSample) -> str:
    return (
        f"| {sample.request_type} | {sample.item_id} | {sample.seconds:.1f} "
        f"| {sample.usage.model_calls} | {sample.usage.input_tokens:,} "
        f"| {sample.usage.output_tokens:,} | {sample.outcome} |"
    )
