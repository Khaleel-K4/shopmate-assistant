"""Phase 5: run the REAL customer agent on the golden set and record what it did.

One recorded run feeds three steps: 5.3 (is the answer correct?), 5.4 (did the agent
behave right: tools, refusals, tickets?) and 5.5 (how long did it take?). So the agent
is paid for once, not three times. The records are saved to evals/runs/agent_runs.jsonl
and committed: they are the evidence behind the numbers in the reports.

How one case runs:
* As the case's demo customer (customer_id looked up by email, like a login would give),
  in a fresh conversation: one message, no memory.
* The tools run on the REAL dev database and retriever, through RecordingBackend, which
  writes down every backend call: search queries with the files and scores that came
  back, order lookups, order lists, ticket requests.
* create_ticket never reaches the database: the recorder notes the request and returns
  a fake ticket id, so an eval run leaves no rows behind. It still checks ownership with
  the real find_order, exactly like the real insert does, so a ticket about another
  customer's order still gets "no ticket".

The cache: a case already recorded with the same question, model and system prompt is
not run again (run_key). That makes a run that stopped (rate limit, daily quota) resume
where it stopped. Code changes outside the prompt are not detected: the runner's
--rerun flag forces new answers.
"""

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel

from shopmate.agents.customer_agent import SYSTEM_PROMPT, run_customer_agent
from shopmate.agents.golden_set import GoldenCase
from shopmate.db.orders import OrderDetails, OrderSummary
from shopmate.observability import ModelUsage, record_usage
from shopmate.rag.store import RetrievedChunk
from shopmate.tools.customer_tools import ToolBackend, build_customer_tools

# What the recorder answers instead of inserting a ticket. Real ticket ids are small
# numbers; a big round one is easy to recognise in a recorded reply.
FAKE_TICKET_ID = 90001


@dataclass(frozen=True)
class ToolCallRecord:
    """One call that reached the backend (calls with invalid arguments never do)."""

    tool: str  # the agent's tool name, e.g. "get_order_status"
    args: dict[str, Any]  # what the model asked for (never customer_id: that's the login's)
    # A small summary of what came back:
    # search_policies -> {"chunks": [{"file", "heading", "score"}, ...]} (before the
    #   tool's MIN_POLICY_SCORE filter), get_order_status -> {"found": bool},
    # list_my_orders -> {"order_ids": [...]}, create_support_ticket -> {"ticket_id": int | None},
    # any of them -> {"error": "<exception name>"} if the backend failed.
    result: dict[str, Any]


@dataclass(frozen=True)
class AgentRun:
    case_id: str
    cache_key: str  # run_key() of the inputs this answer was made from
    question: str
    customer: str  # demo login email
    model: str
    answer: str  # what the customer would see (after the backend's cleaning)
    citations: tuple[str, ...]
    answered: bool  # False = "not sure" or the fallback (the UI then offers a ticket)
    tool_activity: tuple[str, ...]
    tool_calls: tuple[ToolCallRecord, ...]
    seconds: float  # wall-clock time of the whole agent run (model calls + tools)
    run_at: str  # UTC, ISO 8601
    # Model calls and tokens of the whole run (agent + any call inside a tool). None in
    # records made before step 5.5, which didn't count them.
    usage: ModelUsage | None = None


@dataclass
class RecordingBackend:
    """Wraps the real backend: the same answers, but every call is written down, and
    tickets are never saved."""

    real: ToolBackend
    calls: list[ToolCallRecord] = field(default_factory=list)

    def search_policies(self, query: str) -> list[RetrievedChunk]:
        args = {"query": query}
        chunks = self.recorded("search_policies", args, lambda: self.real.search_policies(query))
        self.calls.append(ToolCallRecord("search_policies", args, {"chunks": summarize(chunks)}))
        return chunks

    def find_order(self, customer_id: int, order_id: int) -> OrderDetails | None:
        args = {"order_id": order_id}
        order = self.recorded(
            "get_order_status", args, lambda: self.real.find_order(customer_id, order_id)
        )
        self.calls.append(ToolCallRecord("get_order_status", args, {"found": order is not None}))
        return order

    def list_orders(self, customer_id: int, limit: int) -> list[OrderSummary]:
        args = {"limit": limit}
        orders = self.recorded(
            "list_my_orders", args, lambda: self.real.list_orders(customer_id, limit)
        )
        order_ids = [order.order_id for order in orders]
        self.calls.append(ToolCallRecord("list_my_orders", args, {"order_ids": order_ids}))
        return orders

    def create_ticket(
        self, customer_id: int, subject: str, message: str, order_id: int | None
    ) -> int | None:
        args = {"subject": subject, "message": message, "order_id": order_id}
        owns_order = self.recorded(
            "create_support_ticket",
            args,
            lambda: order_id is None or self.real.find_order(customer_id, order_id) is not None,
        )
        ticket_id = FAKE_TICKET_ID if owns_order else None
        self.calls.append(ToolCallRecord("create_support_ticket", args, {"ticket_id": ticket_id}))
        return ticket_id

    def recorded(self, tool: str, args: dict[str, Any], action: Callable[[], Any]) -> Any:
        """Run `action`; if it fails, write the failure down before passing it on."""
        try:
            return action()
        except Exception as error:
            self.calls.append(ToolCallRecord(tool, args, {"error": type(error).__name__}))
            raise

    def as_backend(self) -> ToolBackend:
        return ToolBackend(
            search_policies=self.search_policies,
            find_order=self.find_order,
            list_orders=self.list_orders,
            create_ticket=self.create_ticket,
        )


def summarize(chunks: list[RetrievedChunk]) -> list[dict[str, Any]]:
    """File, heading and score of each chunk: enough to check retrieval, without the text."""
    return [
        {"file": chunk.source_file, "heading": chunk.heading, "score": round(chunk.score, 4)}
        for chunk in chunks
    ]


def run_key(case: GoldenCase, model_name: str) -> str:
    """A fingerprint of what the answer depends on that is easy to see change."""
    parts = [case.question, case.customer, model_name, SYSTEM_PROMPT]
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()


def run_case(
    case: GoldenCase,
    customer_id: int,
    model: BaseChatModel,
    model_name: str,
    real_backend: ToolBackend,
) -> AgentRun:
    """Ask the agent the case's question as its customer and record everything.

    Errors from the model (rate limit, timeout) pass through: they say nothing about the
    agent's quality, so the runner retries or stops instead of recording them.
    """
    recorder = RecordingBackend(real_backend)
    tools = build_customer_tools(customer_id, recorder.as_backend())
    with record_usage() as usage:
        started = time.perf_counter()
        reply = run_customer_agent(case.question, model, tools)
        seconds = time.perf_counter() - started
    return AgentRun(
        case_id=case.id,
        cache_key=run_key(case, model_name),
        question=case.question,
        customer=case.customer,
        model=model_name,
        answer=reply.answer,
        citations=tuple(reply.citations),
        answered=reply.answered,
        tool_activity=tuple(reply.tool_activity),
        tool_calls=tuple(recorder.calls),
        seconds=round(seconds, 2),
        run_at=datetime.now(UTC).isoformat(timespec="seconds"),
        usage=usage.usage(),
    )


# --- The records file (JSONL, one run per line) ---------------------------------------------


def load_runs(path: Path) -> dict[str, AgentRun]:
    """Saved runs by case id. No file yet = nothing saved."""
    if not path.exists():
        return {}
    runs = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            run = run_from_dict(json.loads(line))
            runs[run.case_id] = run
    return runs


def save_runs(path: Path, runs: list[AgentRun]) -> None:
    """Write all runs (the whole file each time, so a stopped run keeps every finished case)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(asdict(run), ensure_ascii=False) for run in runs]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_from_dict(item: dict[str, Any]) -> AgentRun:
    """JSON has lists, not tuples: convert back so a loaded run equals the saved one."""
    return AgentRun(
        case_id=item["case_id"],
        cache_key=item["cache_key"],
        question=item["question"],
        customer=item["customer"],
        model=item["model"],
        answer=item["answer"],
        citations=tuple(item["citations"]),
        answered=item["answered"],
        tool_activity=tuple(item["tool_activity"]),
        tool_calls=tuple(ToolCallRecord(**call) for call in item["tool_calls"]),
        seconds=item["seconds"],
        run_at=item["run_at"],
        usage=ModelUsage(**item["usage"]) if item.get("usage") else None,
    )
