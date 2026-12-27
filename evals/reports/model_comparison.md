# ShopMate model comparison

GPT-OSS matched Gemini on all ten checks and had a 52% lower median response time. Qwen returned responses fastest but missed two checks. This is a small screening run with one scored response per case.

| Model | Passed | Median call | Initial HTTP 429s observed |
|---|---:|---:|---:|
| gemini-3.5-flash-lite | 10/10 | 1.289 s | 0 |
| openai/gpt-oss-120b | 10/10 | 0.617 s | 0 |
| qwen/qwen3.8-27b | 8/10 | 0.344 s | 4 |

## Case results in seconds

Each entry passed unless marked otherwise. Times include the request and response parsing, excluding pacing and retry waits.

| Case | Gemini | GPT-OSS | Qwen |
|---|---:|---:|---:|
| return-en | 1.562 | 0.609 | 0.266 |
| warranty-ar | 1.016 | 0.625 | 0.516 |
| unknown | 0.516 | 0.234 | 0.219 |
| lookup-en | 1.828 | 0.500 | 0.297 |
| lookup-ar | 0.437 | 0.454 | 0.390 |
| route-en | 1.000 | 0.625 | 0.203 (failed) |
| route-ar | 0.953 | 0.515 | 0.188 |
| sql | 4.969 | 0.844 | 0.656 |
| invoice_01.pdf | 3.532 | 1.047 | 0.578 (failed) |
| invoice_09.pdf | 1.907 | 1.703 | 1.031 |

## What happened

Qwen classified a question about suppliers with flagged invoices as `other` instead of `data_question`. It also returned an empty list for the two line items on invoice 01. All three preserved the incorrect printed total on invoice 09.

The Groq models ran concurrently. Four initial Qwen requests hit rate limits and were retried individually. All four then returned answers. No incorrect answer was retried. The rate limits may reflect shared usage. Gemini used the earlier recorded run via the Google integration, which can retry internally. All outputs were rescored with the same checks.

## Scope

The [runner](../compare_models.py) supplies fixed policy excerpts, checks citations and key facts, tests a missing answer, inspects proposed tool calls and staff routes, checks a guarded SQL count on two in-memory fixtures and compares two synthetic invoices with ground truth. These are individual model calls. Full conversation quality, retrieval and production throughput remain unmeasured.

Run `uv run python evals/compare_models.py` with the local Gemini and Groq credentials. Outputs stay in the ignored `evals/.cache` directory. This report records the original comparison.
