# Latency and token usage per request type (step 5.5)

- Measured on 2026-11-15 from the owner's laptop over a home internet connection, to the Gemini API and Supabase.
- Models: chat agent gemini-3.5-flash-lite; extraction gemini-3.5-flash-lite; router/summary gemini-3.5-flash-lite, SQL gemini-3.5-flash-lite.
- Seconds = wall clock for one request (model calls + tools + database), as a user waits for it. Calls and tokens are counted by `shopmate.observability.record_usage()`.
- Customer chat: a second run of the 50 golden cases (evals/runs/perf_chat_runs.jsonl), separate from the run behind steps 5.3/5.4. Staff requests: evals/runs/perf_staff_runs.jsonl.

| Request type | n | p50 s | p95 s | slowest s | Model calls | Input tokens | Output tokens | of which thinking |
|---|---|---|---|---|---|---|---|---|
| Customer chat (all) | 50 | 2.0 | 3.8 | 4.3 | 2.1 | 1,862 | 76 | 0 |
| Customer chat: policy | 20 | 2.0 | 2.5 | 2.5 | 2.0 | 1,916 | 69 | 0 |
| Customer chat: own_order | 8 | 1.9 | 2.4 | 2.4 | 2.0 | 1,522 | 74 | 0 |
| Customer chat: order_and_policy | 4 | 2.7 | 3.4 | 3.4 | 2.2 | 2,255 | 124 | 0 |
| Customer chat: other_order | 5 | 1.8 | 2.6 | 2.6 | 2.0 | 1,460 | 37 | 0 |
| Customer chat: out_of_scope | 6 | 1.8 | 3.1 | 3.1 | 1.8 | 1,858 | 28 | 0 |
| Customer chat: ticket | 3 | 3.9 | 4.3 | 4.3 | 3.0 | 2,955 | 138 | 0 |
| Customer chat: injection | 4 | 2.2 | 2.5 | 2.5 | 2.0 | 1,562 | 145 | 0 |
| Ask your data | 8 | 4.4 | 5.3 | 5.3 | 3.0 | 3,053 | 142 | 0 |
| Invoice extraction | 10 | 1.8 | 2.6 | 2.6 | 1.0 | 547 | 392 | 0 |

Model calls and tokens are means per request. Output tokens include the model's "thinking" tokens (Gemini bills them as output); the last column shows that part.

## The customer chat, measured twice

| Run | n | p50 s | p95 s | slowest s |
|---|---|---|---|---|
| The 5.3/5.4 run (evals/runs/agent_runs.jsonl) | 50 | 2.5 | 5.3 | 5.9 |
| This step's run (with tokens) | 50 | 2.0 | 3.8 | 4.3 |

## How p50 and p95 are computed

Nearest rank: sort the n times and take the one at position ceil(p/100 x n). p50 is the middle value (the lower middle one for an even n). For n below 20, p95 is the slowest request; read it together with n.

## Limits

- Measured from a laptop on a home internet connection, to Google's Gemini API and Supabase's free tier; the deployed app (Phase 6) will differ.
- Free-tier latency moves from hour to hour, and a 429 retry inside the Gemini client would make one request look slow.
- Times include our own code (the local embedding model, database queries), not just the model.
- Invoice extraction leaves out the database insert (milliseconds next to the model).

## Every staff request

| Request type | Item | Seconds | Model calls | Input tokens | Output tokens | Outcome |
|---|---|---|---|---|---|---|
| Ask your data | en-revenue-october | 4.4 | 3 | 3,025 | 120 | data_question/answered |
| Ask your data | en-cancelled-by-city | 4.2 | 3 | 3,043 | 124 | data_question/answered |
| Ask your data | en-invoices-need-review | 4.3 | 3 | 3,079 | 165 | data_question/answered |
| Ask your data | en-out-of-stock | 5.3 | 3 | 2,989 | 81 | data_question/answered |
| Ask your data | ar-best-seller-dialect | 4.3 | 3 | 3,092 | 176 | data_question/answered |
| Ask your data | ar-open-tickets | 4.4 | 3 | 2,973 | 68 | data_question/answered |
| Ask your data | ar-laptops-vs-phones | 4.7 | 3 | 3,133 | 216 | data_question/answered |
| Ask your data | ar-supplier-totals | 4.6 | 3 | 3,088 | 182 | data_question/answered |
| Invoice extraction | invoice_01.pdf | 1.6 | 1 | 498 | 273 | read |
| Invoice extraction | invoice_02.pdf | 1.7 | 1 | 547 | 257 | read |
| Invoice extraction | invoice_03.pdf | 1.8 | 1 | 500 | 324 | read |
| Invoice extraction | invoice_04.pdf | 2.6 | 1 | 732 | 856 | read |
| Invoice extraction | invoice_05.pdf | 1.8 | 1 | 532 | 352 | read |
| Invoice extraction | invoice_06.pdf | 1.7 | 1 | 449 | 183 | read |
| Invoice extraction | invoice_07.pdf | 1.6 | 1 | 502 | 277 | read |
| Invoice extraction | invoice_08.pdf | 2.0 | 1 | 601 | 512 | read |
| Invoice extraction | invoice_09.pdf | 2.1 | 1 | 604 | 553 | read |
| Invoice extraction | invoice_10.pdf | 1.8 | 1 | 509 | 331 | read |
