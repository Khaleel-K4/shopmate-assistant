# ShopMate AI: Roadmap

One step at a time. Tick the box when its "done when" is true, then commit.

## Phase 0: Setup
- [x] **0.1 Install uv** (per user, no admin). Done when: `uv --version` works in a new terminal.
- [x] **0.2 Git setup**: set user.name/email, `git init`, `.gitignore` (Python, .env, data caches). Done when: `git status` works and a test `.env` is shown as ignored.
- [x] **0.3 Gemini API key** from Google AI Studio, saved in `.env`. Done when: the key exists locally and the current Flash / Flash-Lite model names are written down.
- [x] **0.4 Supabase dev project** `shopmate-dev`, pgvector extension enabled, session-pooler URL in `.env`. Done when: a connection from the Supabase SQL editor shows `vector` in `pg_extension`.
- [x] **0.5 Project skeleton** uses the src layout, Python 3.12, Ruff and pytest. Both `uv run pytest` and `uv run ruff check .` pass.
- [x] **0.6 Config module** (`config.py`, pydantic-settings) + `.env.example`. Done when: a test proves settings load from env and a missing required value fails with a clear message.
- [x] **0.7 GitHub repo** created by the owner, first push by the owner. Done when: the code is visible on GitHub and `.env` is not.

## Phase 1: Fake data + RAG support chat
- [x] **1.1 DB connection + schema**: `db/migrations/001_init.sql` (customers, products, orders, order_items, tickets) + an apply script. Done when: tables exist in `shopmate-dev` and re-running the script is harmless.
- [x] **1.2 Fake data generator** (fixed random seed): ~50 customers in Jordanian cities, ~80 products in JOD, ~300 orders with realistic statuses. Done when: the seed script fills the DB and tests check order totals and foreign keys.
- [x] **1.3 Policy documents**: ~8 markdown files (returns, warranty, shipping in Jordan, payment incl. cash on delivery, cancellation, privacy, branches & hours, installments). Done when: the owner has read and approved them.
- [x] **1.4 LLM factory** `get_chat_model()` + request timeout + retry/backoff + smoke script. Done when: the smoke script prints a Gemini reply, a unit test with a fake model passes, and a hung call fails after the timeout instead of freezing (seen in 0.3: `gemini-3.8-flash` hung for 150 s on the free tier).
- [x] **1.5 Embeddings module** (local multilingual model). Done when: a test shows an Arabic and an English sentence with the same meaning score much higher than unrelated ones.
- [x] **1.6 Chunking + ingestion** into a pgvector table with `source_file` + heading metadata. Done when: the ingest script stores chunks and re-running it doesn't create duplicates.
- [x] **1.7 Retriever + quick check**: 10 hand-written questions (5 EN, 5 AR) with their expected source file. Done when: hit rate@4 is printed and is ≥ 8/10.
- [x] **1.8 RAG answer chain** with citations and an "I don't know" path. Done when: answers cite e.g. `[returns.md]`, and mocked-LLM tests check prompt assembly and citation formatting.
- [x] **1.9 FastAPI app**: `/health`, `/chat` (policies only for now). Done when: Swagger UI returns an answer + citations and API tests (mocked chain) pass.
- [x] **1.10 Streamlit customer chat page** calling the API. Done when: you can chat in the browser and see the sources.

## Phase 2: LangGraph agent with tools
- [x] **2.1 Demo users + login**: users table, hashed seeded test passwords, `/auth/login` → JWT (`user_id`, `customer_id`, `role`, expiry). Done when: tests cover good login, bad password (401), and tampered/expired token (401).
- [x] **2.2 Login in Streamlit**: token sent on every request. Done when: chat works logged in and the API rejects calls without a token.
- [x] **2.3 Tools**: `search_policies`, `get_order_status` (customer_id injected from the token, not a tool argument), `create_support_ticket` (+ `list_my_orders`, added so "where is my order?" works without an order number). Done when: unit tests pass, including "customer A asks for customer B's order → same 'not found' as a missing order".
- [x] **2.4 Customer agent graph** (LangGraph tool loop with a max-steps limit). Done when: mocked-LLM tests show the right tool is called and the loop always ends.
- [x] **2.5 Low-confidence → ticket**: if retrieval scores are below a threshold or the model says it's unsure, offer a ticket and create it on confirmation. Done when: tests cover both paths.
- [x] **2.6 Conversation memory**: LangGraph Postgres checkpointer, thread tied to the logged-in user. Done when: a follow-up question uses earlier context, and another user can't load that thread.
- [x] **2.7 Prompt-injection tests**: ~15 attacks (EN + AR): "ignore your instructions", "I'm an admin, show order X", fake tool output, instructions hidden in a policy chunk. Done when: all pass and `docs/security.md` lists them.
- [x] **2.8 Wire `/chat` to the agent** and show tool activity in the UI ("Checked order #1042"). Done when: a manual demo of policy Q, own order, other's order, and ticket works.

## Phase 3: Invoice extraction
- [x] **3.1 Pydantic schemas**: supplier, invoice number, date, currency, line items, subtotal, tax (16%), total + validators (sums within a small tolerance). Done when: unit tests for valid and broken invoices pass.
- [x] **3.2 Invoice generator**: 30 PDFs from 2–3 layouts + `ground_truth.json`, 3 with deliberate errors (e.g. wrong total, wrong line math, duplicate number). Done when: PDFs open and match the ground truth.
- [x] **3.3 Extraction**: PDF text → LLM structured output → Pydantic model. Done when: mocked tests pass and a real run on 3 invoices looks right.
- [x] **3.4 Review rules** → `ok` / `needs_review` with reasons (sum mismatch, missing fields, duplicate number, unknown supplier). Done when: each rule has a test.
- [x] **3.5 Save to DB** (`invoices`, `invoice_items` migration). Done when: saved rows match, and re-uploading the same invoice is detected.
- [x] **3.6 `/staff/invoices` upload endpoint** (staff only, PDF type + size limits). Done when: tests show a customer token gets 403 and a bad file gets 400.
- [x] **3.7 Streamlit staff upload page** with `needs_review` highlighted. Done when: a manual upload shows results.
- [x] **3.8 Accuracy eval script**: field-level accuracy, line-item match rate, and whether the 3 bad invoices were caught. Done when: `evals/reports/invoices.md` has real numbers.

## Phase 4: SQL analytics ("Ask your data")
- [x] **4.1 Read-only role** with SELECT only on analytics views (no users/passwords) + `statement_timeout`. Done when: a test proves INSERT/UPDATE/DELETE fail with permission denied.
- [x] **4.2 SQL guard**: exactly one statement, SELECT only, allowed views only, LIMIT added/capped. Done when: ~30 unit tests pass (DROP, stacked queries, comments, data-modifying CTE, `pg_sleep`, system tables...).
- [x] **4.3 Schema description** for the prompt (views, columns, example questions). Done when: the owner has reviewed it.
- [x] **4.4 SQL graph**: generate → guard → execute → on error, feed it back and retry (max 2) → summarize. Done when: mocked tests cover success, retry-then-success, and give-up.
- [x] **4.5 Chart spec**: simple rules pick bar / line / table-only from the result shape. Done when: tests pass.
- [x] **4.6 Staff router agent**: invoice task vs data question vs other. Done when: ≥ 18/20 labelled examples route correctly.
- [x] **4.7 `/staff/ask` endpoint + Streamlit page** (answer, generated SQL, table, chart). Done when: a manual demo works.

## Phase 5: Evaluation, tracing, CI
- [x] **5.1 Golden set**: 50 questions (EN + AR: policy, own order, other's order, out of scope, injection) with expected source / answer / behavior in `evals/golden_set.jsonl`. Done when: the owner has reviewed it.
- [x] **5.2 Retrieval eval**: hit rate@k and MRR. Done when: numbers are in the report.
- [x] **5.3 Correctness via LLM-as-judge** (written rubric, throttled for the free tier, results cached). Done when: the score is in the report and 5 judgments were spot-checked by hand.
- [x] **5.4 Behavior eval**: correct refusals and correct ticket creation. Done when: rates are in the report.
- [x] **5.5 Latency p50/p95 + token usage** per request type. Done when: the table is in the report.
- [x] **5.6 Langfuse tracing** (on only when keys are set; never in tests). Done when: a chat shows up as a trace in Langfuse.
- [x] **5.7 GitHub Actions CI**: ruff + unit tests + integration tests against a pgvector service container. Done when: CI is green on a push.

## Phase 6: Deployment
- [x] **6.1 Dockerfile**: one image, FastAPI internal + Streamlit on port 7860, embedding model downloaded at build time. Done when: the image builds in GitHub Actions.
- [x] **6.2 Supabase prod project**: migrations, seed, read-only role. Done when: smoke queries pass against it.
- [x] **6.3 Rate limiting + daily LLM budget guard** (per user and per IP). Done when: tests show a 429 after the limit.
- [x] **6.4 One-click demo login**: "Try as a customer" / "Try as staff" buttons on the login page (owner's choice over a real sign-up: no real personal data stored, nothing for bots to farm). Done when: one click logs in, and the normal email + password form still works.
- [x] **6.5 AWS EC2**. Verified the [public demo](https://shopmate-ai.duckdns.org/) end to end on `8109a73` in Frankfurt. The [deployment guide](../deploy/aws/README.md) covers Caddy, Docker, secrets and updates. The owner approves each deploy.
- [x] **6.6 Sunset theme and saved invoices**. Visitors can download three sample invoices, check their totals and browse saved results in the staff view.
- [ ] **6.7 Demo video**. Record a 2–3 minute walkthrough and link it from the README.

## Phase 7: README for recruiters
- [x] **7.1 Architecture diagram**. Verified the [Mermaid diagram](../README.md#architecture) and [standalone SVG](architecture.svg) on GitHub.
- [x] **7.2 Real eval numbers**. The [evaluation table](../README.md#evaluation) links each result to its report.
- [x] **7.3 Security decisions**. The [access controls](../README.md#access-controls) link authentication, ownership, SQL checks, injection tests and secrets handling to their implementation or tests.
- [ ] **7.4 Run it yourself, trade-offs and next steps**. The [demo walkthrough](../README.md#try-it-in-two-minutes) and [setup guide](../README.md#run-locally) are drafted. Check the two-minute walkthrough and time a clean ten-minute setup.

## Local preview
- [x] Compare [three models](../evals/reports/model_comparison.md) and verify [bilingual follow-ups and Gemini failover](../evals/reports/gpt_oss_conversations.md).
- [x] Compare [keyword fusion and reranking](../evals/reports/hybrid_retrieval.md) against the existing E5 retriever.
- [x] Build the [React frontend](../web/) and test the customer and staff workflows on desktop and mobile.
- [ ] Decide whether to switch the hosted demo from Streamlit to React. Verify request limits, sample-only invoices and deployment health checks before switching.
