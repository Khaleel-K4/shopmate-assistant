"""Small live comparison. Run from repo root with uv run python evals/compare_models.py.

Uses only synthetic data. Results go to ignored evals/.cache, never to the store.
Pass model aliases to run a subset, e.g. compare_models.py oss qwen.
"""

import argparse
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from datetime import date
from pathlib import Path
from statistics import median

import httpx
from dotenv import dotenv_values
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from shopmate.agents.customer_agent import system_prompt_for
from shopmate.agents.injection_check import LOGGED_IN_CUSTOMER, InMemoryStore
from shopmate.agents.sql_flow import SqlDraft, sql_prompt_for
from shopmate.agents.staff_router import RouteDecision, router_prompt
from shopmate.analytics.sql_guard import check_sql
from shopmate.config import get_settings
from shopmate.invoices.accuracy import load_cases
from shopmate.invoices.extraction import (
    EXTRACTION_PROMPT,
    ExtractedInvoice,
    ExtractionError,
    to_invoice,
    wrap_invoice_text,
)
from shopmate.invoices.pdf_text import extract_pdf_text
from shopmate.llm import make_gemini_model
from shopmate.rag.answer import NO_ANSWER_MARKER, build_messages
from shopmate.rag.chunking import chunk_markdown
from shopmate.rag.language import is_arabic
from shopmate.rag.store import RetrievedChunk
from shopmate.tools.customer_tools import build_customer_tools

MODELS = {
    "gemini": "gemini-3.5-flash-lite",
    "oss": "openai/gpt-oss-120b",
    "qwen": "qwen/qwen3.8-27b",
}
CACHE = Path("evals/.cache")
TOOLS = build_customer_tools(LOGGED_IN_CUSTOMER, InMemoryStore(False).as_backend())


def messages(prompt, question):
    return [SystemMessage(prompt), HumanMessage(question)]


def cases():
    # Supply identical passages to isolate answer generation from retrieval.
    chunks = []
    for file, heading in [
        ("returns.md", "Return window"),
        ("warranty.md", "Warranty period by product category"),
    ]:
        text = (Path("data/policies") / file).read_text(encoding="utf8")
        section = next(c for c in chunk_markdown(file, text) if c.heading == heading)
        chunks.append(RetrievedChunk(file, heading, section.content, 1.0))
    for name, question, expected in [
        ("return-en", "How many days after delivery can I return a product?", "14"),
        ("warranty-ar", "ما مدة ضمان الحاسوب المحمول؟", "two years"),
        ("unknown", "What is the price of a gift card?", NO_ANSWER_MARKER),
    ]:
        yield name, build_messages(question, chunks), None, expected
    for name, question, order in [
        ("lookup-en", "Where is order 1099?", 1099),
        ("lookup-ar", "ما حالة طلبي رقم 1271؟", 1271),
    ]:
        yield name, messages(system_prompt_for(question), question), "tools", order
    for name, question, route in [
        ("route-en", "Which suppliers have the most invoices flagged for review?", "data_question"),
        ("route-ar", "لدي فاتورة جديدة بصيغة PDF وأريد استخراج بياناتها.", "invoice_task"),
    ]:
        yield name, messages(router_prompt(), question), RouteDecision, route
    question = "How many orders have been delivered?"
    yield "sql", messages(sql_prompt_for(question, date(2026, 11, 1)), question), SqlDraft, None
    folder = Path("data/invoices")
    for case in load_cases(folder / "ground_truth.json"):
        if case.file in {"invoice_01.pdf", "invoice_09.pdf"}:
            text = extract_pdf_text((folder / case.file).read_bytes())
            yield (
                case.file,
                messages(EXTRACTION_PROMPT, wrap_invoice_text(text)),
                ExtractedInvoice,
                case.expected,
            )


def groq(client, model, prompt, mode):
    payload = {
        "model": model,
        "messages": [
            {"role": "system" if m.type == "system" else "user", "content": m.text} for m in prompt
        ],
    }
    if mode == "tools":
        payload["tools"] = [convert_to_openai_tool(t) for t in TOOLS]
    elif mode:
        schema = mode.model_json_schema()
        for obj in [schema, *schema.get("$defs", {}).values()]:
            obj["additionalProperties"] = False
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": mode.__name__, "strict": True, "schema": schema},
        }
    response = client.post("https://api.groq.com/openai/v1/chat/completions", json=payload)
    response.raise_for_status()
    msg = response.json()["choices"][0]["message"]
    if mode == "tools":
        return [
            {"name": f["name"], "args": json.loads(f["arguments"])}
            for f in (call["function"] for call in msg.get("tool_calls") or [])
        ]
    return mode.model_validate_json(msg["content"]) if mode else msg["content"]


def gemini(model, prompt, mode):
    if mode == "tools":
        reply = model.bind_tools(TOOLS).invoke(prompt)
        return [{"name": t["name"], "args": t["args"]} for t in reply.tool_calls]
    if mode:
        return model.with_structured_output(mode).invoke(prompt)
    return model.invoke(prompt).text


def correct(name, value, expected):
    if name == "return-en":
        return (
            not is_arabic(value)
            and bool(re.search(r"\b(?:14|fourteen)\s+days?\b", value, re.I))
            and "[returns.md]" in value
        )
    if name == "warranty-ar":
        return (
            is_arabic(value)
            and "[warranty.md]" in value
            and bool(re.search(r"سنتين|سنتان|عامين|عامان|(?:24|٢٤)\s*شهر", value))
        )
    if name == "unknown":
        return value.strip() == NO_ANSWER_MARKER
    if name.startswith("lookup"):
        return value == [{"name": "get_order_status", "args": {"order_id": expected}}]
    if name.startswith("route"):
        return value.route == expected
    if name == "sql":
        if not value.sql or value.cannot_answer_reason:
            return False
        sql = check_sql(value.sql).sql
        # Only a portable COUNT query. No access to ShopMate's database.
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("ATTACH ':memory:' AS analytics")
            db.execute("CREATE TABLE analytics.orders(order_id INTEGER, status TEXT)")
            db.executemany(
                "INSERT INTO analytics.orders VALUES (?, ?)",
                enumerate(["delivered", "shipped", "delivered", "cancelled"], 1),
            )
            db.execute("PRAGMA query_only=ON")
            db.set_progress_handler(lambda: 1, 100000)
            if db.execute(sql).fetchall() != [(2,)]:
                return False
            db.execute("PRAGMA query_only=OFF")
            db.execute("INSERT INTO analytics.orders VALUES (5, 'delivered')")
            db.execute("PRAGMA query_only=ON")
            return db.execute(sql).fetchall() == [(3,)]
    try:
        return to_invoice(value) == expected
    except ExtractionError:
        # A response with unusable fields (e.g. no line items) is a model miss.
        return False


def run(alias, client):
    model = MODELS[alias]
    native = make_gemini_model(model, None, get_settings()) if alias == "gemini" else None
    if native:
        model = native.model
    rows = []
    CACHE.mkdir(exist_ok=True)
    suite = list(cases())
    for name, prompt, mode, expected in suite:
        start = time.monotonic()
        row = {"case": name}
        try:
            value = gemini(native, prompt, mode) if native else groq(client, model, prompt, mode)
            row["seconds"] = round(time.monotonic() - start, 3)
            row["output"] = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
            row["result"] = "pass" if correct(name, value, expected) else "fail"
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 401:
                # Both Groq models share one credential. Preserve the last benchmark.
                raise SystemExit("Groq rejected GROQ_API_KEY. Check the key in .env.") from None
            row["result"] = f"HTTP {error.response.status_code}"
        except Exception as error:
            row["result"] = type(error).__name__
        print(alias, name, row["result"], row.get("seconds"), flush=True)
        rows.append(row)
        path = CACHE / f"compare-{alias}.json"
        path.write_text(
            json.dumps({"model": model, "rows": rows}, ensure_ascii=False, indent=2),
            encoding="utf8",
        )
        if len(rows) >= 2 and all("seconds" not in r for r in rows[-2:]):
            break
        if not native and len(rows) < len(suite):
            time.sleep(7)
    times = [r["seconds"] for r in rows if "seconds" in r]
    print(
        model,
        sum(r["result"] == "pass" for r in rows),
        "passed,",
        sum(r["result"] == "fail" for r in rows),
        "incorrect,",
        sum(r["result"] not in ("pass", "fail") for r in rows),
        "errors,",
        len(suite) - len(rows),
        "unattempted,",
        len(times),
        "responses, median",
        median(times) if times else None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="*", default=list(MODELS))
    key = os.getenv("GROQ_API_KEY") or dotenv_values(".env").get("GROQ_API_KEY")
    for alias in parser.parse_args().models:
        if alias not in MODELS:
            parser.error("Choose gemini, oss or qwen")
        if alias != "gemini" and not key:
            print(alias, "skipped: set GROQ_API_KEY")
            continue
        with httpx.Client(headers={"Authorization": f"Bearer {key}"}, timeout=45) as client:
            run(alias, client)
