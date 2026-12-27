# ShopMate AI

[**Try the live demo**](https://shopmate-ai.duckdns.org/) · [Architecture](#architecture) · [Evaluation](#evaluation) · [Run locally](#run-locally)

ShopMate is a retail assistant that answers questions in English and Modern Standard Arabic. Customers can track orders and check store policies. Staff can turn a question into a chart or find a mistake in a supplier invoice.

The **hosted demo** runs the [React and TypeScript frontend](#react-frontend-local-preview) with FastAPI. GPT-OSS 120B on Groq handles both model roles. Gemini 3.5 Flash-Lite handles fallback calls. Both providers may receive conversation context and tool results. Use fictional data only. Streamlit is available locally.

**What changed for Arabic speakers?** In a [13-question retrieval test](evals/reports/retrieval_eval.md), translating Arabic questions before search raised the number of first-place matches from **5 to 12**.

## Try it in two minutes

Choose a demo account on the home page. No sign-up required. Log out to switch roles.

| Choose | Try | What to look for |
| --- | --- | --- |
| **Customer support** | “Where is order 1271?” | The assistant looks up Hala’s order and shows that it has shipped. |
| **Same chat** | هل يمكنني تغيير عنوان التوصيل لهذا الطلب؟ | The assistant should remember the order, explain in Arabic that the address cannot change after shipping as described in [shipping.md](data/policies/shipping.md). Citation display varies by answer. |
| **Staff workspace** → **Ask your data** | “Show the number of orders per shipping city as a bar chart.” | Compare the chart and table, then select the **View query** icon. |
| **Supplier invoices** → **Saved invoices** | Select `invoice_09.pdf`. | The [printed total](ui/samples/invoice_09.pdf) is **100 JOD too high**. The review shows the arithmetic and preserves the original amount. |

The demo accounts are shared. The fictional dataset uses Jordanian cities, prices in JOD and local store policies. The default limit is three AI requests per minute across both roles. Use fictional information only. The public site accepts [three sample PDFs](ui/samples/). Selecting a sample counts toward the limit even when the result is already saved. Local mode also accepts custom text-based PDFs and sends [extracted text](src/shopmate/invoices/extraction.py) to the configured model provider.

## Architecture

[Open the standalone architecture diagram (SVG)](docs/architecture.svg)

Caddy handles HTTPS on a single [AWS EC2 instance](deploy/aws/README.md) in Frankfurt. [FastAPI](src/shopmate/api/app.py) serves the React bundle and the same-origin API under `/api`. The backend calls [Groq and Gemini through LangChain](src/shopmate/llm.py) and controls database access.

```mermaid
flowchart TD
    accTitle: ShopMate AI request paths
    accDescr: React calls FastAPI through Caddy. The backend calls GPT-OSS with Gemini fallback and runs separate customer, analytics and invoice workflows before accessing PostgreSQL.
    web("Browser via HTTPS") --> proxy("Caddy") --> ui("React UI") --> api("FastAPI<br/>JWT and rate limits")
    model("GPT-OSS 120B via Groq<br/>Gemini fallback") <-.-> api

    api --> chat["Customer chat<br/>LangGraph tool loop"]
    api --> ask["Staff analytics<br/>Routing and SQL drafts"]
    api --> pdf["Supplier invoices<br/>PDF text extraction"]

    chat --> tools["Local E5 embeddings<br/>Own orders and tickets"]
    ask --> guard["SQLGlot validation<br/>Read-only analytics role"]
    pdf --> checks["Pydantic validation<br/>Totals and duplicates"]

    tools --> db[("Supabase<br/>Postgres · pgvector search")]
    guard --> db
    checks --> db

    classDef entry fill:#492D51,stroke:#996E9E,color:#FFFFFF
    classDef task fill:#FFE5D7,stroke:#C8402A,color:#46212A
    classDef check fill:#FFF5DF,stroke:#AD721B,color:#452E16
    classDef store fill:#DDF4ED,stroke:#218471,color:#123C35
    class web,proxy,ui,api,model entry
    class chat,ask,pdf task
    class tools,guard,checks check
    class db store
    linkStyle default stroke:#92768F,stroke-width:1.5px
```

- **Customer chat.** A [bounded LangGraph loop](src/shopmate/agents/customer_agent.py) selects tools. [Policy search](src/shopmate/rag/pipeline.py) uses English search terms. If a query still arrives in Arabic, the pipeline translates it. E5 embeds the query locally and [pgvector ranks the passages](src/shopmate/rag/store.py). The agent checks citations against files found on that turn and offers a ticket when it lacks evidence.
- **Staff analytics.** The [router](src/shopmate/agents/staff_router.py) sends data questions to a [SQL workflow](src/shopmate/agents/sql_flow.py) with up to two retries. [Chart selection](src/shopmate/analytics/chart_spec.py) depends on the shape of the returned rows.
- **Invoices.** The [processing pipeline](src/shopmate/invoices/processing.py) checks the file hash before calling the model. It checks again inside the save transaction to prevent concurrent duplicate inserts. [Review rules](src/shopmate/invoices/review.py) flag discrepancies without correcting the supplier’s figures.

## Evaluation

The [ten-case model comparison](evals/reports/model_comparison.md) and [bilingual conversation review](evals/reports/gpt_oss_conversations.md) informed the production model choice. These small trials used different conditions from the recorded Gemini evaluations below.

**Translating Arabic queries improved retrieval.** Across the same 13 Arabic questions, the expected policy ranked first in 5 cases with direct multilingual search and 12 after translation. The [comparison](evals/reports/retrieval_eval.md) scores source files, so a hit can still point to the wrong section.

| What was measured | Recorded result | Test conditions |
| --- | --- | --- |
| [Policy retrieval](evals/reports/retrieval_eval.md) | 23/25 first, 25/25 in the top four | English and Arabic questions over eight policy files |
| [Hybrid section search](evals/reports/hybrid_retrieval.md) | Reranking the top four moved the target section to first place in 18/25 cases compared with 16/25 for E5 | Offline replay with saved Arabic translations. Both kept 25/25 targets in the top four. |
| [Exact section retrieval](evals/reports/section_retrieval.md) | Adding document titles and section headings changed first-place hits from 13 to 15 in English and 11 to 10 in Arabic | 16 paired questions, searched directly without translation. This measures the retriever alone. |
| [Factual answers](evals/reports/correctness.md) | 32/33 correct, one partial | The agent and judge used the same model. A human agreed with 4/5 selected judgments. |
| [Agent behavior](evals/reports/behavior.md) | 48/50 passed all applicable checks | Tool choice, refusals, ticket requests, language and data exposure |
| [Invoice extraction](evals/reports/invoices.md) | 210/210 fields, 164/164 line items, 3/3 errors caught | 30 generated PDFs across three layouts, no scans |
| [Customer chat latency](evals/reports/latency.md) | Median 2.0 s, p95 3.8 s | 50 requests from a development laptop, before the AWS deployment |

One [Arabic refund question](evals/reports/behavior.md#cases-that-did-not-behave-right) shows why the checks are separate. The judge accepted the policy explanation, but the agent skipped the order lookup needed to identify the customer’s payment method.

**Why keep E5?** Unrestricted keyword fusion pushed the Friday delivery rule from second to sixteenth. Reranking only the four retrieved sections protected coverage, but first-place hits fell from 15/16 to 14/16 on a separate English set. The app already sends all four qualifying sections to the model. The experiment did not establish a gain in answer quality. Reproduce it with `uv run python evals/run_hybrid_eval.py`.

The recorded agent runs used Gemini Flash-Lite. Results can change with model settings, data and network conditions. See the [50 customer cases](evals/golden_set.jsonl) and [recorded responses](evals/runs/agent_runs.jsonl).

## Access controls

| Boundary | Enforcement |
| --- | --- |
| Customer identity | [FastAPI verifies the token and role](src/shopmate/auth/dependencies.py). [Tools](src/shopmate/tools/customer_tools.py) bind the customer ID before the model sees them. [Database tests](tests/integration/test_order_queries.py) cover attempts to access another customer’s orders. |
| Conversation history | The [Postgres checkpointer](src/shopmate/agents/memory.py) scopes each conversation to the verified user. [Isolation tests](tests/integration/test_conversation_memory.py) reuse the same conversation ID across users. |
| Generated SQL | The [SQL guard](src/shopmate/analytics/sql_guard.py) parses one read-only query, checks allowed views and functions, and caps results at 200 rows. The [executor](src/shopmate/analytics/executor.py) sets a five-second timeout under a [restricted role](tests/integration/test_analytics_permissions.py). |
| Public invoices | [AWS Compose](deploy/aws/compose.yml) enables sample mode. The [API](src/shopmate/api/staff.py) checks the PDF bytes by SHA-256 and the [history query](src/shopmate/db/invoices.py) filters saved records by the same hashes. |
| Prompt injection | [Adversarial unit tests](tests/unit/test_injection_defenses.py) make the model follow hostile instructions to test what the backend still blocks. A separate [live-model evaluation](evals/reports/prompt_injection.md) resisted 16/16 scripted attempts with in-memory tools. |

[Security notes](docs/security.md) cover remaining risks. [Git ignores local secrets](.gitignore), [Docker limits the build context](.dockerignore), and [CI](.github/workflows/ci.yml) checks the image for planted dummy secrets.

## Run locally

You need [uv](https://docs.astral.sh/uv/), a [Gemini API key](https://aistudio.google.com/apikey), and PostgreSQL with pgvector. The project pins Python 3.12. Run the following from the repository root. Skip the Docker command if you already have a separate Supabase development project.

```sh
uv sync --locked
docker compose up -d --wait postgres
```

The local setup uses [GPT-OSS 120B on Groq](https://console.groq.com/keys) for chat, translation, staff requests and invoice extraction. Gemini Flash-Lite handles failed model calls, including rate limits. Leave `GROQ_API_KEY` empty to use Gemini alone. Prompts, tool results and invoice text may reach both providers during failover. Use fictional data. Restart the backend after changing settings. See the [bilingual conversation checks](evals/reports/gpt_oss_conversations.md).

Copy [`.env.example`](.env.example) to `.env` if you don’t already have one. For the bundled [local database](docker-compose.yml), use the settings below. Replace the angle-bracket placeholders. The example file includes commands to generate the JWT key and analytics password. Use the same analytics password in both places.

```dotenv
LLM_PROVIDER=groq
GROQ_API_KEY=<your-groq-key>
LLM_MODEL=openai/gpt-oss-120b
LLM_MODEL_LITE=openai/gpt-oss-120b
GEMINI_API_KEY=<your-gemini-key>
GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite
JWT_SECRET_KEY=<random-signing-key>
DATABASE_URL=postgresql://postgres:local-dev-password@127.0.0.1:5432/postgres
ANALYTICS_DB_PASSWORD=<random-hex-password>
ANALYTICS_DATABASE_URL=postgresql://shopmate_analytics:<random-hex-password>@127.0.0.1:5432/postgres
```

For Supabase, use the session pooler URL formats in the example file instead of the two localhost URLs. Leave Langfuse keys blank to keep [tracing](src/shopmate/observability.py) off.

Initialize an empty development database. The first policy import downloads the embedding model.

```sh
uv run python scripts/migrate.py
uv run python scripts/seed.py
uv run python scripts/ingest_policies.py
uv run uvicorn shopmate.api.app:app --host 127.0.0.1 --port 8000
```

Once the [API health check](http://127.0.0.1:8000/health) responds, open a second terminal in the same directory.

### React frontend (local preview)

![Local React welcome screen with customer and staff demo options](docs/react-preview.png)

In **Ask your data**, the code icon beside the chart and table controls opens **View query**. Staff can inspect and copy the SQL and see how many rows the read-only query returned. Failed queries are labelled as drafts.

With Node.js 22.12 or later, start the [web client](web/) and open [ShopMate on port 5173](http://127.0.0.1:5173/).

```sh
cd web
npm ci
npm run dev
```

Vite proxies `/api` to FastAPI on loopback port 8000. The two demo roles use the same public accounts as Streamlit. Refreshing signs you out. The order panel opens the most recent shipped order if available and lists up to ten recent orders. Policy links open the English source files included at build time. Sample invoice checks use the normal upload and save workflow.

Run `npm run build` to type-check and bundle. Run `npx playwright install chromium` once or set `BROWSER_PATH` to an existing Chromium browser, then run `npm test` in `web/`. The browser tests use mocked API responses on a separate port and require no API keys.

### Streamlit (existing interface)

From the repository root, run the following command to use the existing interface.

```sh
uv run streamlit run ui/app.py --server.address 127.0.0.1
```

Open [ShopMate](http://127.0.0.1:8501/) or the [API docs](http://127.0.0.1:8000/docs). To reproduce the public invoice restrictions, set `SHOPMATE_INVOICE_MODE=samples` in both terminals before starting the servers. In PowerShell, run `$env:SHOPMATE_INVOICE_MODE = "samples"`. On macOS or Linux, run `export SHOPMATE_INVOICE_MODE=samples`.

### Checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run pytest -m integration
```

Unit tests mock model calls. Integration tests use the seeded development database. Use a dedicated test database for this suite. It applies pending migrations and exercises database permissions.

- Run `uv run pytest -m model` to check local embeddings. The first run downloads the model.
- Run `uv run pytest -m llm` to test the configured providers with the seeded database and ingested policies. These calls use API quota.
- Run `uv run python evals/run_section_eval.py` to repeat the [section comparison](evals/reports/section_retrieval.md) with local E5 embeddings.
- Run `uv run python evals/run_behavior_eval.py` to regenerate the [behavior report](evals/reports/behavior.md) from recorded responses without spending model quota.

## Trade-offs and next steps

- [Rate limits](src/shopmate/rate_limiter.py) live in memory. A restart resets them. Multiple API workers would need shared counters.
- [PDF extraction](src/shopmate/invoices/pdf_text.py) requires selectable text. The next evaluation should include unfamiliar layouts and scans before adding OCR.
- The [customer evaluation](evals/reports/behavior.md) starts a new conversation for each question. A small [multi-turn review](evals/reports/gpt_oss_conversations.md) covers follow-ups manually. Automated multi-turn scoring remains future work.
