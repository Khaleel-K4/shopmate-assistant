"""Smoke test: ask the real customer agent one question as a demo customer.

Usage (from the repository root, so .env is found):
    uv run python scripts/smoke_agent.py "Where is my order 1099?"
    uv run python scripts/smoke_agent.py --email ibrahim.haddad30@example.com "وين طلبي؟"

Memory: every run prints its conversation id. Pass it back to ask a follow-up in the
same conversation (saved in Postgres, so this works across runs):
    uv run python scripts/smoke_agent.py --conversation <id> "When was it placed?"

Uses REAL free-tier quota: 2-3 model calls per question, plus one lite call for an
Arabic policy search. Needs the DB migrated + seeded and the policies ingested.

With Langfuse keys in .env (step 5.6), the question is sent to Langfuse as a "chat" trace,
exactly like a /chat request, and the script prints the trace's link.

No password is asked: this is a local developer tool that already has database
access. In the app, the customer_id comes only from a verified login token.
"""

import argparse
import sys
import time
import uuid

from shopmate.agents.customer_agent import run_customer_agent
from shopmate.agents.memory import postgres_checkpointer, thread_id_for
from shopmate.db.connection import get_connection
from shopmate.db.users import get_user_by_email
from shopmate.observability import flush_traces, trace_request, trace_url
from shopmate.rag.pipeline import get_answer_model
from shopmate.tools.customer_tools import build_customer_tools

DEFAULT_EMAIL = "hala.momani19@example.com"


def main() -> int:
    """Run the agent once and print the reply. Returns the process exit code."""
    parser = argparse.ArgumentParser(description="Ask the customer agent one question.")
    parser.add_argument("question", help="the customer's message")
    parser.add_argument("--email", default=DEFAULT_EMAIL, help="a demo customer's email")
    parser.add_argument(
        "--conversation", help="continue this conversation id (default: start a new one)"
    )
    args = parser.parse_args()

    # Arabic output must not crash a Windows console that isn't set to UTF-8.
    sys.stdout.reconfigure(encoding="utf-8")

    with get_connection() as conn:
        user = get_user_by_email(conn, args.email)
    if user is None or user.customer_id is None:
        print(f"{args.email} is not a customer login. Run scripts/seed.py.", file=sys.stderr)
        return 1

    conversation_id = args.conversation or str(uuid.uuid4())
    try:
        thread_id = thread_id_for(user.id, conversation_id)
    except ValueError:
        print(f"Not a conversation id (UUID): {conversation_id}", file=sys.stderr)
        return 1

    tools = build_customer_tools(user.customer_id)
    started = time.perf_counter()
    try:
        # Traced like a /chat request when Langfuse keys are set (a no-op otherwise).
        with trace_request(
            "chat", user.id, session_id=conversation_id, request_input=args.question
        ) as trace:
            with postgres_checkpointer() as checkpointer:
                reply = run_customer_agent(
                    args.question, get_answer_model(), tools, checkpointer, thread_id
                )
            trace.set_output(reply.answer)
    except Exception as error:
        # Typical causes: 429 (free-tier rate limit), timeout, paused database.
        elapsed = time.perf_counter() - started
        print(f"FAILED after {elapsed:.1f} s: {type(error).__name__}", file=sys.stderr)
        return 1
    finally:
        # A short script must send its buffered trace before it exits.
        flush_traces()

    elapsed = time.perf_counter() - started
    print(f"Customer: {args.email} (customer_id {user.customer_id})")
    print(f"Tools used: {reply.tool_activity or 'none'}")
    print(f"Answer ({elapsed:.1f} s, answered={reply.answered}):\n{reply.answer}")
    print(f"Citations: {reply.citations or 'none'}")
    print(f"Conversation: {conversation_id}  (pass --conversation to follow up)")
    print(f"Trace: {trace_url(trace.trace_id) or 'off (no Langfuse keys in .env)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
