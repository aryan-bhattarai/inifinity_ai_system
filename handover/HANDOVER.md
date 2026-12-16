# INFINITY AI (COPOMIS AI) — Project Handover

> **Start here.** This is the main handover document. It explains what the system is, how it is put
> together, where every feature lives (file and line numbers), how to run and deploy it, and which
> problems and open decisions the next owner inherits. Six detailed part documents (listed at the
> end) go file by file and line by line.
>
> **Snapshot:** written 2026-12-08 against git commit `9c987d9` on branch `main` (123 commits, first
> commit 2026-07-22). At that time there was one uncommitted change (`database/scripts/select_script.sql`,
> scratch queries) and four untracked files (see section 10). **Line numbers refer to that commit.**
> If the code changes, a line number may move; the function or class name next to it will still find it
> (search for the name).

---

## Contents

1. [What the system is, in plain words](#1-what-the-system-is-in-plain-words)
2. [The big picture (architecture)](#2-the-big-picture-architecture)
3. [Folder map: what is in every folder](#3-folder-map-what-is-in-every-folder)
4. [Feature map: where every feature lives](#4-feature-map-where-every-feature-lives)
5. [The life of one question, end to end](#5-the-life-of-one-question-end-to-end)
6. [Running it on a laptop](#6-running-it-on-a-laptop)
7. [Configuration essentials](#7-configuration-essentials)
8. [Deployment and operations](#8-deployment-and-operations)
9. [Database and the daily data refresh](#9-database-and-the-daily-data-refresh)
10. [Risks, open issues and decisions still to make](#10-risks-open-issues-and-decisions-still-to-make)
11. [Things that exist only outside the repository](#11-things-that-exist-only-outside-the-repository)
12. [First-week checklist for the new owner](#12-first-week-checklist-for-the-new-owner)
13. [Glossary](#13-glossary)
14. [Index of the detailed part documents](#14-index-of-the-detailed-part-documents)

---

## 1. What the system is, in plain words

INFINITY AI (named **COPOMIS AI** in the code; COPOMIS is the core-banking system it reads from) is a
**backend service that lets bank and co-operative managers ask questions about their financial data in
plain language** — for example *"What is our total deposit today?"*, *"How did loans change since
Shrawan?"*, *"Compare branch 001 and 002"*, *"Show the CD ratio trend this fiscal year"* — and get a
written answer (and sometimes a chart) back.

Key facts:

- **It is an API, not a website.** A frontend (built by another team) calls it over HTTP. A small demo
  page (`streamlit_app.py`) exists only for demonstrations.
- **Multi-tenant.** Many institutions ("**clients**", e.g. a bank) can use it. Each client has
  **branches**. A head-office user sees every branch of their client; a branch user sees only their own
  branches. A user can never see another client's data. Who may sign in, and to which branches, is
  stored in a separate **control database** (schema `control`).
- **The AI never writes SQL.** Older documents talk about "text-to-SQL"; that design was replaced.
  Today the language model can only call a fixed set of **19 tools** (Python functions with fixed,
  parameterised SQL). The database does the arithmetic (pre-computed tables and views); the model picks
  the right tool and explains the result. The rule is *"the database computes, the AI explains"*.
- **Every answer must be backed by data fetched in that same turn** (the "grounding check"). If no data
  was fetched, the user gets an honest "I could not find data" message instead of a guess.
- **Security is layered:** signed access tokens, branch filters inside every tool, an external
  **LLM Guard** service that scans every question and every answer (prompt-injection, toxicity etc.),
  least-privilege database logins, rate limits, and production start-up checks. The guard **fails
  closed**: if it is unreachable, chat questions are refused.
- **It understands the Nepali calendar** (Bikram Sambat, BS): Nepali month names (Shrawan, Bhadra, …),
  BS dates, and the Nepali fiscal year (Shrawan 1 to end of Ashadh).
- **Technology:** Python 3.13, FastAPI (HTTP + Server-Sent Events streaming), LangGraph/LangChain
  (the agent), SQL Server (data, control DB, conversation log), Redis (sessions, refresh tokens,
  short-term chat memory, rate limits), gRPC (to the LLM Guard), LLM providers chosen by configuration
  (Groq, OpenAI, Gemini, OpenRouter or a self-hosted OpenAI-compatible server), Plotly (charts as SVG).

---

## 2. The big picture (architecture)

```
                         ┌──────────────────────────────────────────────┐
  Frontend (other team)  │  FastAPI app   app/api/main.py               │
  or streamlit_app.py ──►│  - login / refresh / logout  (app/auth/*)    │
   HTTPS/HTTP + Bearer   │  - quick questions (fixed SQL, no AI)        │
   token                 │  - conversation history                      │
                         │  - /api/chat/stream  ──► LangGraph agent     │
                         │  - /healthz /readyz  (app/api/health.py)     │
                         └───────┬───────────┬───────────┬──────────────┘
                                 │           │           │
          ┌──────────────────────┘           │           └─────────────────────┐
          ▼                                  ▼                                 ▼
 ┌──────────────────┐   ┌────────────────────────────────────────┐   ┌───────────────────┐
 │ Redis            │   │ Agent graph  app/agent/graph.py         │   │ SQL Server        │
 │ - refresh tokens │   │  load memory → input Guard → classifier │   │ - control.* (who  │
 │ - login lockout  │   │  → executor LLM ⇄ tools → grounding     │   │   may log in)     │
 │ - rate limits    │   │  → tag → output Guard → log → save mem  │   │ - vw_* views,     │
 │ - chat memory    │   └──────┬──────────────┬───────────────────┘   │   DIM_* tables    │
 └──────────────────┘          │              │                       │   (bank figures)  │
                               ▼              ▼                       │ - dbo.conversation│
                   ┌───────────────────┐  ┌──────────────────────┐   │   _turns (log)    │
                   │ LLM Guard (gRPC)  │  │ LLM providers         │   └───────────────────┘
                   │ GPU server :50050 │  │ primary + secondary   │            ▲
                   │ 3 replicas + LB   │  │ (+ classifier model)  │            │
                   └───────────────────┘  └──────────────────────┘   tools in app/tools/* →
                                                                     app/services/copomis_data_service.py
```

**Layers inside the code** (each in its own package, talking through small interfaces):

| Layer | Package | One-line job |
|---|---|---|
| HTTP API | `app/api/` | Routes, request/response models, auth dependency, rate limit, health, middleware |
| Authentication & tenancy | `app/auth/`, `app/tenancy/` | Login against the control DB, tokens, refresh sessions, lockout; client → data source |
| Agent | `app/agent/` (+ `app/agent/nodes/`) | The LangGraph pipeline that turns a question into a checked answer |
| Prompts | `app/prompts/` | All instructions sent to the language models |
| Tools | `app/tools/` | The 19 functions the model may call (data, summaries, chart) |
| Data services | `app/services/` | Fixed SQL against the views; user/branch rights; history and turn-log services |
| Metric definitions | `app/metric_definitions/`, `config/metrics.yaml` | Which account heads make up each business metric |
| Security | `app/security/`, `app/validator/`, `proto/` | LLM Guard gRPC client, PII redaction, output checks |
| LLM gateway | `app/llm/` | Creates model clients from settings; primary → secondary failover; circuit breaker |
| Memory | `app/memory/` | Short-term chat memory in Redis, isolated per client/user/scope/conversation |
| Persistence | `app/repositories/`, `app/models/` | Conversation log (write) and history (read) in SQL Server |
| Usage & cost | `app/usage/`, `config/model_pricing.json` | Tokens and cost per turn |
| Logging | `app/logger/` | Structured console logging and redaction helpers |
| Configuration | `app/config.py`, `app/startup_checks.py`, `.env` | All settings; production refuses unsafe settings |
| Charts | `app/plotting/` | Plotly → SVG |

---

## 3. Folder map: what is in every folder

| Folder / file | What it holds | Detailed in |
|---|---|---|
| `app/api/` | FastAPI app and routes (`main.py`), token check (`auth.py`), `/healthz` `/readyz` (`health.py`), request-id + security headers (`middleware.py`), request/response models (`models.py`), quick questions (`quick_questions_handler.py`), per-user rate limit (`rate_limit.py`) | Part 1 |
| `app/auth/` | Login service, token service (JWT), refresh-token service and Redis store, scrypt password hashing, login throttle, control-DB directory (`sqlserver_directory.py`), branch catalogue, scope rules, error types, factories | Part 1 |
| `app/security/` | LLM Guard gRPC client (`guard_client.py`), PII detector, sanitiser, pipeline, models; `generated/` = protoc output from `proto/analytics_guard.proto` (do not edit by hand) | Part 1 |
| `app/validator/` | LLM output validator (length/structure checks) | Part 1 |
| `app/config.py` | Every setting (≈76), read from `.env` | Part 1 §5 |
| `app/startup_checks.py` | Production refuses to start with unsafe settings | Part 1 |
| `app/agent/` | `graph.py` (the pipeline wiring), `state.py`, `turn_config.py`, `executor_call.py`, `grounding.py`, `date_hint.py`, `scope_policy.py`, `tool_output.py`, `utils.py`, `config_keys.py` | Part 2 |
| `app/agent/nodes/` | One file per pipeline step (22 nodes): memory, security, classifier, 8 executors, tool execution, validator, grounding, tagging, output guard, fallbacks, persistence | Part 2 |
| `app/prompts/` | Classifier prompt, one prompt per executor, shared schema/metric rules, conversational and scope-guard texts | Part 2 §4 |
| `app/tools/` | `summary_tools.py` (10 database-computed summary tools), `copomis_tools.py` (8 row/data tools + access control), `analytics_tools.py` (chart tool), `__init__.py` (registry) | Part 3 |
| `app/services/` | `copomis_data_service.py` (all data SQL), `user_service.py` (`UserContext`, branch filter), `database_service.py` (SQLAlchemy engine), `conversation_history_service.py`, `direct_turn_log_service.py`, `audit_database_service.py`, `analytics_service.py` (dead code) | Part 3 / Part 4 |
| `app/tenancy/` | `data_source.py`: picks the database for a client id; refuses unknown clients | Part 3 |
| `app/metric_definitions/` | Loads/validates `config/metrics.yaml`; plans DB sync | Part 3 |
| `app/plotting/` | `graph_factory.py`: Plotly chart → SVG | Part 3 |
| `app/models/` | Conversation turn/history records, Nepali month names, tags | Part 3 / Part 4 |
| `app/llm/` | `factory.py` (create clients per provider), `service.py` (failover, circuit breaker, timeouts) | Part 4 |
| `app/memory/` | Redis short-term memory, key builder (`thread_key.py`) | Part 4 |
| `app/repositories/` | Conversation log + history interfaces and SQL Server implementations | Part 4 |
| `app/usage/` | Token/cost callback, pricing table | Part 4 |
| `app/metrics/` | Metrics collector and token budget service (only used by tests) | Part 4 |
| `app/logger/` | Console/file/JSON/DB loggers, redaction | Part 4 |
| `config/` | `metrics.yaml` (master copy of every metric formula), `model_pricing.json` | Part 3 / Part 4 |
| `database/schema/` | Star schema DDL (10 tables) | Part 5 |
| `database/migration/` | 1 ETL, 2 metric-mapping fix, 3 conversation log, 4 client column, 5 CAGR beginning date, 6 BS month names | Part 5 |
| `database/stored_procedure/` | 4 daily refresh procedures (metrics, rolling stats, ratios, CAGR) | Part 5 |
| `database/views/` | 5 views the app reads (`vw_MetricSnapshot`, `vw_BalanceTrend`, `vw_RatioSnapshot`, `vw_Anomalies`, `vw_CAGR`) | Part 5 |
| `database/control/` | Control DB schema, read-only inspection queries, manual user management SQL | Part 1 / Part 5 |
| `database/quick-questions-answers/` | Fixed SQL for the 4 quick questions | Part 5 |
| `database/scripts/` | Ad-hoc SQL (select/drop/user queries) | Part 5 |
| `scripts/` | Operator tools (users, logins, metrics), launchers, deploy, evaluation, load tests, demo smoke test | Part 6 |
| `tests/` | 41 test files plus a shared fake-objects helper (`tests/auth_support.py`); 512 tests, all passing on 2026-12-08 | Part 6 |
| `docs/` | Older design docs, deployment & demo guides, auth walkthrough, API reference HTML | Part 5 §3 |
| `data/` | Endpoint guide; git-ignored local files (demo credentials, eval runs, metric backups) | Part 5 §4 |
| `deploy/nginx/` | Prepared (not installed) nginx TLS reverse-proxy config | Part 5 |
| `proto/` | gRPC contract of the LLM Guard | Part 1 |
| Root `.bat` files | Windows helpers: run API / Streamlit, stop API, SSH tunnels to the GPU server | Part 5 §5 |
| `streamlit_app.py` | Demo frontend that calls the API | Part 5 §5 |
| `openapi.json`, `docs/api_reference.html` | Generated API description (`python -m scripts.export_openapi`) | Part 5 |
| `AGENTS.md` | Coding/architecture rules for anyone (human or AI) changing the code | — |

---

## 4. Feature map: where every feature lives

Each row: the feature, the main code location (`file:line`), and where the full explanation is.
Part numbers refer to section 14.

### 4.1 API and access

| Feature | Main code | How it works (short) | Details |
|---|---|---|---|
| Login | `app/api/main.py:164-189` → `AuthService.login` `app/auth/login_service.py:90` | Looks up `(client_id, username)` in the control DB (`app/auth/sqlserver_directory.py`), checks the scrypt hash (`app/auth/password.py:55-109`), client/user active, optional `branch_id` may only *narrow* rights; issues access + refresh token | Part 1 §4.1 |
| Login lockout (brute force) | `app/auth/throttle.py:55-113` | Redis counter per client+username; 429 with `Retry-After` | Part 1 §4.1 |
| Access token (JWT) | `TokenService.issue/verify` `app/auth/token_service.py:128`, `:149` | Claims `tid` (client), `sub` (user), `scope` ALL/BRANCHES, `brs` (branches), `sid` (session); algorithm pinned; 15 min | Part 1 §4.2 |
| Refresh token rotation + theft detection | `app/auth/refresh_service.py:76-170`, store `app/auth/refresh_store.py:120-205` | Opaque token, only its SHA-256 hash in Redis; single use; reuse revokes the whole session; 1 h idle / 12 h max; user re-checked on every renewal | Part 1 §4.3 |
| Logout | `app/api/main.py:210-216` → `RefreshService.end` `app/auth/refresh_service.py:144` | Revokes session; always 204 | Part 1 §4.4 |
| Checking the token on every request | `get_current_user` `app/api/auth.py:53-90` | Verifies signature/expiry/issuer/audience, checks Redis revocation, optional `X-Client-Id` must equal token's client (else 403) | Part 1 §4.5 |
| Rate limit per user | `app/api/rate_limit.py:72-119` | Redis counter `rate:<client>:<user>`, shared by `/api/chat/quick` and `/api/chat/stream`; default `20/minute` | Part 1 §4.6 |
| Request id + security headers + HSTS | `RequestContextMiddleware` `app/api/middleware.py:51-108` | `X-Request-ID` on every response; one log line per request | Part 1 §4.7 |
| Health / readiness | `app/api/health.py:126-142` (probes `:53-123`) | `/healthz` liveness; `/readyz` checks Redis, control DB, data DB, Guard (`chat_available`) | Part 1 §4.8 |
| CORS and API docs toggle | `app/api/main.py:119-150` | Origins from `CORS_ALLOWED_ORIGINS`; `/docs` only in development or `ENABLE_API_DOCS` | Part 1 §4.15 |
| Production start-up checks | `app/startup_checks.py:37-83` (called `app/api/main.py:129`) | Refuses to start with weak JWT key, `sa` login, wildcard CORS, fail-open guard, etc. | Part 1 |
| Quick questions ("bubbles") | `app/api/main.py:240-275`, `execute_quick_question` `app/api/quick_questions_handler.py:99` | 4 fixed questions, SQL from `database/quick-questions-answers/`, no AI, branch-filtered, logged | Part 1 §4.9 |
| Conversation history | `app/api/main.py:278-314` → `app/services/conversation_history_service.py` → `app/repositories/sqlserver_conversation_history_repository.py:87-164` | Filtered by client **and** user from the token; others' chats answer 404; cursor paging | Part 4 §3.9 |
| Chat streaming (SSE) | `chat_stream` `app/api/main.py:317-392` | Runs the graph in "updates" mode; sends `tool_start`, `token`, `chart`, `error`, `done` events; only Guard-checked text is sent | Part 1 §2 |

### 4.2 The AI agent

| Feature | Main code | How it works (short) | Details |
|---|---|---|---|
| Pipeline wiring | `build_graph` `app/agent/graph.py:224-334` | Registers 22 nodes and their edges | Part 2 §1 |
| Per-turn config (who is asking) | `build_turn_config` `app/agent/turn_config.py:39-75` | Puts user, client, branches, thread id, usage collector into the LangGraph config; tools read it from there, never from the model | Part 2 §3.13 |
| Short-term memory | load `app/agent/nodes/load_memory_node.py:41`, save `app/agent/nodes/save_memory_node.py:37`; store `app/memory/redis_memory.py:51-147`; key `app/memory/thread_key.py:32-61` | Last 2 questions + final answers, 24 h; key = client + user + branch-scope hash + conversation | Part 4 §3.4 |
| Input security scan | `security_node` `app/agent/nodes/security_node.py:42`; client `AnalyticsGuardClient.scan_input` `app/security/guard_client.py:102` | gRPC call to the LLM Guard; violation → `security_fallback_node` | Part 1 §4.10, Part 2 §3.8 |
| Intent classification / routing | `app/agent/nodes/intent_classifier_node.py:96-172`, prompt `app/prompts/classifier_prompt.py`, routing `app/agent/graph.py:117-139` | Small LLM returns a route (balance, ratio, trend, anomaly, comparison, report, validation, conversational, scope_guard); errors fall back to balance | Part 2 §3.2 |
| "Is this question about our data?" | `app/agent/scope_policy.py:63-80`, `app/agent/nodes/scope_guard_node.py:39-185` | Corrects wrong refusals of "my/our institution" questions; polite refusal for out-of-scope topics | Part 2 §3.6 |
| Small talk | `app/agent/nodes/conversational_node.py` | Fixed text replies (no LLM call) for greetings, thanks, "who are you", "what can you do" (lists metrics from `config/metrics.yaml`) | Part 2 §3.7 |
| Executors (one per question type) | `app/agent/nodes/*_executor_node.py`, shared `prepare_executor_call` `app/agent/executor_call.py:52-83` | System prompt + branch context + date hint + memory; binds that executor's tool list; `tool_choice="required"` until data was fetched | Part 2 §3.3 |
| Running tools | `tool_execution_node` `app/agent/nodes/tool_execution_node.py:68-145` | Runs the model's tool calls with the user context; caps calls per turn; trims output (`app/agent/tool_output.py`) | Part 2 §3.4 |
| Retries / budgets | `result_validator_node` `app/agent/nodes/result_validator_node.py:41-131`; `route_from_validator` `app/agent/graph.py:157-189` | Counts errors (`MAX_TOOL_RETRIES`) and rounds (`MAX_TOTAL_TOOL_CALLS`); over budget → apology | Part 2 §3.4 |
| Grounding (no unbacked answers) | `app/agent/grounding.py:55-130`, `app/agent/nodes/grounding_check_node.py:39-61` | Answer released only if a data tool ran this turn; figures not found in the data are logged as "unverified" | Part 2 §3.5 |
| Nepali dates in questions | `app/agent/date_hint.py:52-112`, `app/models/nepali_calendar.py` | Detects BS dates and month names and adds a hint telling the model to look them up with `get_date_info` | Part 2 §3.12 |
| Response tagging | `app/agent/nodes/response_tagger_node.py:50-73` | Category tag for logging | Part 2 §3.11 |
| Output security scan | `app/agent/nodes/output_sanitization_node.py:43-79`; `scan_output` `app/security/guard_client.py:125` | Guard checks the answer; violation → fixed refusal | Part 2 §3.8 |
| Fallback answers | `app/agent/nodes/graceful_fallback_node.py`, `app/agent/nodes/security_fallback_node.py` | Fixed texts ("could not find data" / "technical issue" / security refusal) | Part 2 |
| Conversation log + cost | `create_persist_conversation_node` `app/agent/nodes/persist_conversation_node.py:96-152`; cost `app/usage/pricing.py:99-133`; token callback `app/usage/callback.py:43-116` | One row per turn in `dbo.conversation_turns` with tokens, USD cost, models, status | Part 4 §3.7-3.8 |
| LLM failover | `LLMService` `app/llm/service.py:49-472`; clients `LLMFactory.create_client` `app/llm/factory.py:128` | Primary with timeout → secondary; circuit breaker (`LLM_CIRCUIT_BREAKER_*` settings) sends calls straight to the secondary for a cooldown after repeated primary failures | Part 4 §3.2 |

### 4.3 Data and calculations

| Feature | Main code | Details |
|---|---|---|
| Tool registry | `app/tools/__init__.py` | Part 3 §2 |
| Access control inside every tool (fail closed) | `app/tools/copomis_tools.py` (`_scoped_service` ~`:158-167`), `UserContext.get_branch_filter_codes` `app/services/user_service.py:112` | Part 3 §4.11 |
| Client → database | `SingleDatabaseResolver` `app/tenancy/data_source.py:61-89` | Part 3 §4.10 |
| Totals of any metric (deposits, loans, profit…) with day/month/YoY/FYTD change | `get_metric_totals` `app/tools/summary_tools.py:340-371` | Part 3 §4.1, §4.7 |
| Time series (by BS month, month, week, day) | `get_metric_series` `app/tools/summary_tools.py:374-406` | Part 3 §4.3 |
| Biggest daily moves | `get_largest_changes` `app/tools/summary_tools.py:409-443` | Part 3 §4.3 |
| Account-head breakdown / single account balance | `get_head_breakdown` `:446-488`, `get_account_balance` `:491-539` (same file) | Part 3 §4.1 |
| Ratios (CD ratio etc.) and ratio trends | `get_ratios` `:577-610`, `get_ratio_series` `:613-656`; formulas `RATIO_FORMULAS` `app/services/copomis_data_service.py:69-81` | Part 3 §4.2 |
| Anomalies | `get_anomaly_summary` `app/tools/summary_tools.py:659-700`, `get_anomalies` `app/tools/copomis_tools.py:431`; view `database/views/vw_Anomalies.sql` | Part 3 §4.4 |
| Data quality checks | `check_reconciliation` `:703-744`, `check_data_coverage` `:747-778` (summary_tools.py) | Part 3 §4 |
| Branch comparison | comparison executor + `by_branch` options of the tools | Part 3 §4.5 |
| CAGR / growth | `get_cagr` `app/tools/copomis_tools.py:466`; `database/stored_procedure/sp_RefreshCAGR.sql` | Part 3 §4.6 |
| Total balance (sum of 90.* heads) | `get_total_balance` `app/tools/copomis_tools.py:369` | Part 3 §4.1 |
| Date / BS calendar lookup | `get_date_info` `app/tools/copomis_tools.py:533` | Part 3 §4.8 |
| Charts | `generate_analytical_chart` `app/tools/analytics_tools.py:50-86`, `GraphFactory.create_chart` `app/plotting/graph_factory.py:37` | Part 3 §4.13 |
| Metric formulas (which heads make up "Total Deposits" etc.) | `config/metrics.yaml`, loader `app/metric_definitions/loader.py:136-167`, apply with `scripts/apply_metrics.py` | Part 3 §4.9 |
| All SQL against the bank data | `app/services/copomis_data_service.py` (843 lines; one method per query) | Part 3 §2 |

---

## 5. The life of one question, end to end

What happens when a user types *"What is our total deposit today?"* in the frontend:

1. **Frontend → API.** `POST /api/chat/stream` with `Authorization: Bearer <token>` and
   `{"message": "...", "conversation_id": "<optional uuid>"}`. The body model
   (`app/api/models.py:75-95`) rejects empty or too-long messages (`MAX_CHAT_MESSAGE_CHARS`, 2000).
2. **Who is asking.** `enforce_rate_limit` → `get_current_user` (`app/api/auth.py:53-90`) verifies the
   token and builds a `UserContext` (client, user, branches). Nothing about identity comes from the body.
3. **Turn config.** `build_turn_config` (`app/agent/turn_config.py:39-75`) packs the user context and a
   memory key (client + user + branch-scope fingerprint + conversation id) into the LangGraph config.
4. **Graph runs** (`app/api/main.py:343-345`):
   1. `load_memory_node` loads the last 2 exchanges from Redis.
   2. `security_node` sends the question to the LLM Guard. Blocked → fixed refusal.
   3. `intent_classifier_node` picks a route, here `balance_executor`.
   4. `balance_executor_node` asks the main model, with its tools bound and `tool_choice="required"`.
      The model calls e.g. `get_metric_totals(metric_names=["Total Deposits"])`.
   5. `tool_execution_node` runs the tool **with the user's branches** (from the config, not the model):
      `summary_tools.get_metric_totals` → `CopomisDataService` → parameterised SQL on `vw_MetricSnapshot`.
   6. `result_validator_node` checks the result; the graph goes back to the executor, which now writes
      the answer from the numbers.
   7. `grounding_check_node` confirms data was fetched this turn (else → "could not find data").
   8. `response_tagger_node` tags the category; `output_sanitization_node` sends the answer to the
      Guard. Blocked → fixed refusal.
   9. `persist_conversation_node` writes the turn (question, answer, tokens, cost, models, status) to
      `dbo.conversation_turns`; `save_memory_node` saves the exchange to Redis.
5. **Streaming.** The API sends `tool_start` while tools run, then the whole answer as one `token`
   event (or a `chart` event), then `done` with the `conversation_id` to send next time
   (`app/api/main.py:326-392`).

The full step list with every line number is in Part 2 §3.1; the graph diagram is in Part 2 §1.

---

## 6. Running it on a laptop

Prerequisites: Python 3.13, Docker (for Redis), ODBC Driver 18 for SQL Server, network access to the
SQL Server, and a filled `.env` (copy `.env.example`; set `APP_ENV=development` locally).

```bat
:: 1. create the virtual environment (requirements.txt is the real dependency list)
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

:: 2. Redis (6.2 or newer)
docker start redis-local            (or: docker run -d --name redis-local -p 6379:6379 redis:7)

:: 3. API on port 8090 (interactive docs at http://localhost:8090/docs in development)
run_api.bat

:: 4. check it end to end
.venv\Scripts\python -m scripts.demo_smoke_test

:: 5. optional demo page at http://localhost:8501 (needs the API running)
run_streamlit.bat

:: stop the API
stop_api.bat
```

- **Chat needs the LLM Guard.** Either open the tunnel `connect_guard_only.bat` and set
  `LLM_GUARD_TARGET=tunneled`, or, for a local demo only, `LLM_GUARD_FAIL_OPEN=true` (never on a server).
- **Login needs the control DB settings** (`CONTROL_SQL_*`) and `DATA_SOURCE_CLIENT_IDS`. In
  development, `python -m scripts.provision_demo` creates the control schema, a `demo` client with users,
  the read-only login and fills these settings.
- **Tests:** `.venv\Scripts\python -m pytest -q` (see Part 6 §4). On 2026-12-08 all 512 tests passed. The suite
  is slow (about 14-15 minutes) because prompt builders try a real SQL Server query and wait for the connection
  timeout (`app/services/copomis_data_service.py:799-822`). If the database tunnel is open, those tests read the
  live database (read only). The tests use in-memory fakes and SQLite for everything else. `scripts/test_*.py` are
  manual scripts that use the live database; pytest does not collect them.
- **Note:** `pyproject.toml` / `uv.lock` list only part of the dependencies; use `requirements.txt`
  (unpinned — see section 10).

More: `docs/demo.md` (demo flow, demo users) and Part 6.

---

## 7. Configuration essentials

All settings live in `app/config.py` and are read from `.env` (never commit `.env`). The complete table
of ≈76 settings, with defaults and line numbers, is in **Part 1 §5**. The ones that matter most:

| Group | Settings | Notes |
|---|---|---|
| Environment | `APP_ENV` | `production` turns on the start-up safety checks (`app/startup_checks.py`). `development` relaxes them and enables `/docs`. |
| Server | `API_HOST`, `API_PORT` (8090), `API_WORKERS` | |
| Tokens | `JWT_SIGNING_KEY` (32+ random chars, same on all workers), `JWT_ALGORITHM`, `ACCESS_TOKEN_TTL_SECONDS` (900), `REFRESH_TOKEN_TTL_SECONDS` (3600), `REFRESH_SESSION_MAX_SECONDS` (43200) | Changing the key logs everyone out. |
| Data DB | `DATABASE_TARGET`, `SQL_SERVER`, `SQL_DB`, `SQL_USER`, `SQL_PASSWORD`, `SQL_DRIVER` | Must be a read-only login (`infinity_app_reader`), never `sa`. |
| Control DB | `CONTROL_SQL_SERVER` (empty = same server), `CONTROL_SQL_DB`, `CONTROL_SQL_USER`, `CONTROL_SQL_PASSWORD` | Missing → login answers 503. |
| Tenancy | `DATA_SOURCE_CLIENT_IDS` | Clients served by this database; others are refused. |
| Conversation log | `CONVERSATION_LOG_ENABLED`, `SQL_AUDIT_USER`, `SQL_AUDIT_PASSWORD` | INSERT-only login. |
| Redis | `REDIS_URL` (must contain a password outside development), `SHORT_TERM_MEMORY_TTL_SECONDS`, `SHORT_TERM_MEMORY_WINDOW` | |
| LLM Guard | `LLM_GUARD_TARGET`, `LLM_GUARD_GRPC_URL`, `LLM_GUARD_GRPC_TOKEN`, `LLM_GUARD_CERT_PATH` (`server.crt`), `LLM_GUARD_GRPC_TIMEOUT`, `LLM_GUARD_FAIL_OPEN` (keep `false`) | |
| Models | `PRIMARY_LLM_*`, `SECONDARY_LLM_*`, `CLASSIFIER_LLM_*` (provider, model, API key, timeout), `REPORT_LLM_TIMEOUT` | `PRESENTER_LLM_*` exist but are not used. |
| Limits | `RATE_LIMIT`, `MAX_CHAT_MESSAGE_CHARS`, `MAX_TOOL_RETRIES`, `MAX_TOTAL_TOOL_CALLS`, `MAX_TOOL_CALLS_PER_TURN`, `MAX_TOOL_RESULT_ROWS`, `MAX_TOOL_RESULT_CHARS`, `MAX_PROMPT_CHARS` | Retry/round limits are read at import time: restart after changing. |
| Login lockout | `LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS` | |
| Tracing | `LANGCHAIN_TRACING_V2`, `LANGCHAIN_API_KEY`, `LANGCHAIN_PROJECT` | LangSmith (optional). |

`app/config.py` also contains *presets* (`DATABASE_TARGET`, `LLM_GUARD_TARGET`) with hard-coded internal
IP addresses; it is safer to set the explicit host settings in each environment (Part 1 §6 item 7).

---

## 8. Deployment and operations

Full procedures: `docs/deployment.md` and **Part 6 §2-3, §6**. Summary:

| Part | Where | Started by |
|---|---|---|
| API (uvicorn, port 8090, 2-4 workers) | GPU server `192.168.10.121`, folder `~/infinity_ai_main` (not a git checkout) | `scripts/launch_main.sh` (via `launch_all.sh`) |
| LLM Guard (3 GPU replicas + load balancer, port 50050) | same server, `~/infinity_ai_guard` (separate code base, not in this repo) | `scripts/launch_replicas.sh` (copy installed there) |
| Redis (password-protected system service) | same server | system boot |
| SQL Server | database server `192.168.50.62:1433` (`INFINITY_120_001`) | — |

- **Deploy:** from a clean, committed working tree run `scripts/deploy_to_gpu_server.sh` (git archive →
  scp → checksum → backup of the old deployment and `.env` → compile check → `launch_all.sh --start`).
  Undo: unpack the `~/infinity_ai_main_backup_<time>.tgz` it made.
- **Start/stop/status:** `~/infinity_ai_main/launch_all.sh --start|--stop|--restart|--status`
  (idempotent). **Never run the Guard's `launch_replicas.sh --start` twice** without `--stop` (old
  versions started duplicate load balancers on 50050).
- **Check:** `curl localhost:8090/healthz`, `curl localhost:8090/readyz`, `tail -f ~/infinity_ai_main/api.log`
  (each line carries the `X-Request-ID`).
- **Important network fact:** the GPU server **cannot reach SQL Server by itself**. Today the database
  route is a reverse SSH tunnel opened from the developer's laptop with `connect_gpu_server.bat`
  (`-R 1433`). See section 10, risk #1.
- **TLS** is not set up. `deploy/nginx/infinity-api.conf` is ready; `docs/network_access_request.md` is
  the ready-to-send firewall request.
- **Database logins:** `infinity_app_reader` (SELECT on views/dims/history), `infinity_control_reader`
  (SELECT on schema `control`), `infinity_audit_writer` (INSERT on `dbo.conversation_turns`). Create with
  `python -m scripts.create_app_login` / `provision_demo` using an admin login typed at the prompt.
- **Managing users:** `python -m scripts.manage_control_db add-client | add-user | set-user-active |
  grant-branch | set-password | list-users …` or `database/control/manage_users.sql`. No self-registration.
  Rights changes reach signed-in users at their next token refresh (≤ 15 min).

---

## 9. Database and the daily data refresh

Full explanation: **Part 5 §1-2**. In short:

1. The core-banking system fills one wide table, **`dbo.COPOMIS_LLM`** (one row per date × branch ×
   account head). **Nothing in this repository loads it** — find out who owns that dump.
2. `database/migration/1_master_etl.sql` copies new rows into a **star schema**
   (`DIM_ACCOUNT_HEAD`, `DIM_BRANCH`, `DIM_DATE`, `DIM_METRIC_GROUP`, `MAP_METRIC_ACCOUNT`,
   `FACT_DAILY_BALANCE`). Safe to re-run.
3. Four stored procedures pre-compute, **per date, in date order**: `sp_RefreshDailyMetrics` →
   `sp_RefreshRollingStats` → `sp_RefreshDailyRatios` → `sp_RefreshCAGR` (into `AGG_*` tables).
4. Five views (`vw_MetricSnapshot`, `vw_BalanceTrend`, `vw_RatioSnapshot`, `vw_Anomalies`, `vw_CAGR`) plus
   `DIM_ACCOUNT_HEAD`, `DIM_DATE`, `DIM_BRANCH` are **all the application reads**.
5. **No daily job exists in the repo.** Someone must schedule: ETL, then the four procedures for each
   new date (e.g. a SQL Server Agent job). Without it, answers stay at the last loaded date.
6. Metric formulas: edit `config/metrics.yaml` → `python -m scripts.apply_metrics` (dry run) →
   `--apply --recompute`. See `docs/metrics_formula_guide.txt` (untracked; commit it).

Other tables: `control.client`, `control.app_user`, `control.user_branch_right` (logins) and
`dbo.conversation_turns` (every chat turn; migrations 3 and 4).

---

## 10. Risks, open issues and decisions still to make

Ordered by importance. Each item is explained with file and line numbers in the part named.

### High priority

1. **The live API depends on the developer's laptop.** The GPU server reaches SQL Server only through
   `connect_gpu_server.bat` (reverse tunnel `-R 1433`) run on the departing developer's laptop, with
   their personal SSH account hard-coded in `connect_gpu_server.bat` and `connect_guard_only.bat`.
   When that laptop/account goes, the deployed API loses its database (login answers 503). **Fix:** get
   `docs/network_access_request.md` actioned (server → SQL Server on 1433, office → 443 with TLS), then
   set `DATABASE_TARGET=database_server` on the server. Also move SSH access and the server folders to a
   service or team account. (Part 5 §6, Part 6 §2)
2. **No daily data refresh is scheduled** (section 9). (Part 5 §1.4)
3. **No TLS.** Access tokens travel in clear text on the LAN. Install the nginx config with a
   certificate. (`docs/deployment.md`, Part 5)
4. **Secrets to rotate / check at handover:** the LLM Guard gRPC token (it was in older git history);
   `JWT_SIGNING_KEY` and all SQL login passwords known to the departing developer; the committed PDF
   `docs/Dashboard API Documentation For LLM (3).pdf` contains example login values and a sample JWT for an
   internal dashboard API — check whether they are real, rotate if so, and consider removing the file
   from history. (Part 5 §6)
5. **Data isolation is in the application, not in the database.** All served clients share one data
   database and are separated by branch filters in the tools; there is no `tenant_id`/row-level security,
   and `SingleDatabaseResolver` is only a seam for per-client databases. The branch catalogue and quick
   questions do not filter by client. Adding a second client with its own data needs real work.
   (Part 1 §6 item 8, Part 3 §5 items 12-14)
6. **Dependencies are not pinned.** `requirements.txt` is the real list but unpinned; `pyproject.toml` /
   `uv.lock` are incomplete. A fresh install may pull incompatible versions. Pin from a working `.venv`
   (`pip freeze`). (Part 5 §6)

### Medium priority (correctness and behaviour)

7. **Row limits silently cut results**: row tools use `TOP 50`, then output is trimmed again to 30 rows /
   12 000 characters. Long ranges return only the newest rows. (Part 3 §5 item 2)
8. **Chart SVG may be cut** by the 12 000-character tool-output limit before it reaches the API — verify.
   (Part 3 §5)
9. **`date_resolver` route** is not offered by the classifier prompt, its text answer is passed to the
   balance executor instead of the user, and its tool loop has no round budget. (Part 2 §5 items 1-3)
10. **`tool_execution_node` runs any registered tool**, not only those bound to the current executor
    (branch access is still enforced inside each tool). (Part 2 §5 item 11)
11. **Classifier has no failover**: it calls its model directly; on any error every question goes to the
    balance executor. (Part 4 §4 item 2)
12. **Contradictory prompt rule**: `app/prompts/schema_context.py:58` points the model at
    `get_metric_snapshot`, which no executor offers. (Part 2 §5 item 20)
13. **Raw database error text can reach the model** (and possibly the user) from some tools.
    (Part 3 §5 item 16)
14. **Anchor date and data-range note ignore client/branches**, and fall back to the server's system date
    if the database is down. (Part 3 §5 item 14)
15. **Login lockout is per username, not per IP**: anyone who knows a username can lock that user out for
    15 minutes. The throttle and rate limiter let requests through when Redis is down. (Part 1 §6 items 2-3)
16. **Costs are mostly 0**: `config/model_pricing.json` holds only an unverified `gpt-4o-mini` price; every
    other model is logged at cost 0. (Part 4 §4 item 13)
17. **History read uses the shared read login** and there is no GRANT script for `SELECT` on
    `dbo.conversation_turns` in the repo. The app's own queries are always scoped by client and user, but
    the database login itself can read every user's chats; a dedicated history login would be stricter.
    (Part 4 §4 item 17)
18. **Data model gaps**: some stored columns are always NULL (two ratios, two 30-day ratio changes, trend
    slope/direction, fiscal quarter, holidays); a fresh rebuild needs step 1 of migration 2 (100.x heads);
    `Liquid Assets` currently has the same formula as `Cash & Bank`; `vw_Anomalies` fixes the z-score cut-off
    at 2. (Part 5 §1.5, Part 3 §5)
19. **Open question from earlier work:** `UserService` (legacy core-banking user lookup) may keep revoked
    branches visible because it takes the newest assignment per branch. Needs a business answer. (Part 3 §4.14)

### Low priority / housekeeping

20. **Dead code and unused settings:** `PRESENTER_LLM_*`, `LOG_LEVEL`, `SQL_DIALECT`, `NETWORK_HOSTS`,
    `MAIN_AGENT_PROMPT`, `analytics_service.py`, `app/models/tags.py`, `TenantMismatchError`,
    `SecurityException`, `PIIDetector`/`InputSanitizer` (tests only), `app/validator/models.py`,
    `MetricsCollector`/`TokenBudgetService` (tests only), `DatabaseLogger` (SQLite syntax, unusable on SQL
    Server), several unused `AgentState` keys. (Parts 1, 2, 4)
21. **Outdated documents:** `README.md` is empty; `API_DOCS.md` says port 8000 and misses the `error` event
    and health routes; `docs/project_description.txt` and `data/api_endpoints.md` still describe
    text-to-SQL; `docs/uml_class_diagram.svg` and `docs/view_design_analysis.md` describe designs never
    built (note: `AGENTS.md` calls the UML "the architecture" — this handover describes what is actually
    built); `docs/demo.md` says the app connects as `sa`; regenerate `openapi.json` / `docs/api_reference.html`
    with `python -m scripts.export_openapi`. (Part 5 §3, §6)
22. **Untracked files:** `docs/metrics_formula_guide.txt` and `docs/services addresses.txt` (useful, no
    credentials — commit them); `data/metric_account_mapping.local.xlsx` and
    `data/langsmith_test010_traces.local.xlsx` are not git-ignored and the traces file contains bank figures
    — add `/data/*.local.xlsx` to `.gitignore`. `database/scripts/select_script.sql` has an uncommitted change.
23. **Script problems** (Part 6 §5): `scripts/run_all_aggregations.py` connects with the app login, which is
    read-only after `create_app_login.py`, so it fails; `scripts/create_app_login.py` can write `SQL_ADMIN_*`
    into a `.env` (keep admin credentials off the server); `scripts/deploy/remote_deploy.sh` deletes `docs/` on
    the server; `scripts/test_complete_pipeline.py`, `scripts/test_quick.py` and `scripts/debug_stream.py` still
    send the old login request (HTTP 422); the k6 default host is outdated; the Guard load balancer's `Health`
    can report healthy while a replica is down.
24. **Slow test suite:** see section 6; make the anchor-date lookup injectable or mocked in tests.
25. There are **no TODO/FIXME comments** anywhere in the code; open items are written in module docstrings
    and in the part documents.

---

## 11. Things that exist only outside the repository

These must be handed over separately and **securely** (never paste their contents into tickets, chat or
documents):

| Item | Where it is today | Why it matters |
|---|---|---|
| `.env` (all secrets) | developer laptop; a separate `.env` on the GPU server in `~/infinity_ai_main` | API keys, DB passwords, JWT key, Guard token |
| `server.crt`, `gpu_server.crt`, `office_server.crt` | repo root on the laptop (git-ignored) and the server | TLS certificate pinned by the Guard client (`LLM_GUARD_CERT_PATH`) |
| `docs/demo_accounts.local.md`, `data/START_HERE.local.md`, `data/demo_users.local.csv` | laptop (git-ignored) | demo passwords, staff names |
| `data/eval_runs/`, `data/metric_backups/` | laptop (git-ignored) | evaluation answers (contain bank figures), metric mapping backups |
| Query catalogue `CBS_LLM_Query_Catalogue.xlsx` | developer's OneDrive (path in `scripts/run_query_catalogue.py`) | input for the evaluation run |
| LLM Guard source code | GPU server `~/infinity_ai_guard` (separate project) | the security scanner itself |
| SSH access to the GPU server | developer's personal account | deploys, tunnels |
| Admin SQL login | developer's local `.env` (`SQL_ADMIN_USER/PASSWORD`) | operator scripts |
| LangSmith project | `LANGCHAIN_PROJECT=infinity` | traces of evaluation runs |
| Redis container `redis-local` | developer laptop (Docker) | local development only |

---

## 12. First-week checklist for the new owner

1. Get your own SSH account on the GPU server and an admin SQL login; get the `.env` files and
   certificates through a secure channel.
2. Rotate: JWT signing key (logs everyone out), Guard gRPC token, every SQL login password, LLM provider
   API keys.
3. Get the firewall request (`docs/network_access_request.md`) actioned so the server reaches SQL Server
   without anyone's laptop; set up TLS with `deploy/nginx/infinity-api.conf`.
4. Schedule the daily refresh (ETL + four procedures) as a SQL Server Agent job, and confirm who loads
   `COPOMIS_LLM`.
5. Pin dependencies (`pip freeze > requirements.lock`) from a working environment.
6. Run the test suite (about 15 minutes) and the smoke test (`python -m scripts.demo_smoke_test --base-url ... --chat`).
7. Read `AGENTS.md` (the team's coding rules) and Parts 1-2 of this handover.
8. Commit the untracked guides, ignore the local xlsx files, fix the outdated docs (section 10, item 21).

---

## 13. Glossary

| Term | Meaning |
|---|---|
| **COPOMIS** | The core-banking system whose daily dump (`COPOMIS_LLM`) is the data source. |
| **Client** | An institution (bank/co-operative) using the system. Token claim `tid`. |
| **Branch / branch code** | A branch of a client, e.g. `001`. Users have `scope` ALL (every branch) or BRANCHES (a list, claim `brs`). |
| **Control database** | Schema `control` (client, app_user, user_branch_right): who may sign in and to which branches. |
| **Account head** | A ledger line in the chart of accounts, e.g. `30.1 SAVING DEPOSIT`. Groups and leaves form a tree. |
| **Metric** | A named business figure (Total Deposits, Total Loans, Net Profit, …) = signed sum of account heads (`config/metrics.yaml`). |
| **Stock vs flow** | Stock = a balance at a point in time (deposits). Flow = income/expense that accumulates over the fiscal year and restarts each year (`is_cumulative_fy`). Flows have no CAGR; their "change" is fiscal-year-to-date. |
| **BS / Bikram Sambat** | The Nepali calendar. Months: Baisakh … Chaitra; fiscal year runs Shrawan 1 to end of Ashadh, written e.g. `2081/82`. |
| **CD ratio** | Credit-to-Deposit ratio = loans ÷ deposits (loan-to-deposit). |
| **CAGR** | Compound annual growth rate over 1/3/5 years (`vw_CAGR`). |
| **FYTD / YoY** | Fiscal-year-to-date change / year-on-year change. |
| **LLM Guard** | Separate gRPC service on the GPU server that scans questions and answers for prompt injection and other risks. Fails closed. |
| **Executor** | An agent step specialised in one question type (balance, ratio, trend, anomaly, comparison, report, validation), each with its own prompt and tool list. |
| **Grounding** | The rule that an answer is only released when data was fetched in the same turn. |
| **Quick questions** | Four pre-written questions answered by fixed SQL with no AI. |
| **SSE** | Server-Sent Events: the streaming format of `/api/chat/stream`. |
| **Turn** | One question and its answer; one row in `dbo.conversation_turns`. |
| **Thread id** | The Redis memory key of a conversation: client + user + scope fingerprint + conversation id. |

---

## 14. Index of the detailed part documents

All in this folder. Each one has: a plain-language overview, a file-by-file reference (every class,
function and constant with its line range), step-by-step "how it is implemented" walk-throughs, gotchas,
and "How do I…" recipes.

| Document | Covers |
|---|---|
| [HANDOVER_PART1_API_AUTH_SECURITY.md](HANDOVER_PART1_API_AUTH_SECURITY.md) | `app/api`, `app/auth`, `app/security`, `proto`, `app/validator`, `app/config.py` (every setting), `app/startup_checks.py`, `database/control` — endpoints, SSE events, login, tokens, refresh, rate limit, health, Guard |
| [HANDOVER_PART2_AI_AGENT.md](HANDOVER_PART2_AI_AGENT.md) | `app/agent` (graph, all 22 nodes), `app/prompts` — the pipeline, routing, executors, budgets, grounding, memory, Nepali date hints, prompt catalogue |
| [HANDOVER_PART3_TOOLS_AND_DATA.md](HANDOVER_PART3_TOOLS_AND_DATA.md) | `app/tools`, `app/services`, `app/tenancy`, `app/plotting`, `app/metric_definitions`, `config/metrics.yaml` — tool catalogue, all SQL, metrics, ratios, anomalies, CAGR, access control |
| [HANDOVER_PART4_INFRASTRUCTURE.md](HANDOVER_PART4_INFRASTRUCTURE.md) | `app/llm`, `app/memory`, `app/logger`, `app/usage`, `app/metrics`, `app/repositories`, `app/models` — model providers and failover, Redis memory, cost, conversation log/history |
| [HANDOVER_PART5_DATABASE_DOCS_ROOT.md](HANDOVER_PART5_DATABASE_DOCS_ROOT.md) | `database/` (every SQL file), `docs/`, `data/`, root files, `streamlit_app.py`, nginx — data model, refresh order |
| [HANDOVER_PART6_SCRIPTS_TESTS.md](HANDOVER_PART6_SCRIPTS_TESTS.md) | `scripts/` (deploy, launchers, operator tools, evaluation, load tests), `tests/` — how to deploy, run, test |
