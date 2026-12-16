# Handover Part 4: Infrastructure – LLM gateway, memory, logging, usage/cost, metrics, conversation log

> **Part 4 of the INFINITY AI handover.** Start with [HANDOVER.md](HANDOVER.md) for the overview, the feature map
> and the list of risks. Line numbers refer to git commit `9c987d9` (2026-12-08); if the code has changed since,
> search for the function or class name shown next to the line number.

## 1. Plain-language overview

This part covers the "plumbing" that the agent graph (the LangGraph question-answering flow) stands on. None of it decides *what* to answer; it decides *how* the system talks to language models, remembers the last few questions, writes logs, counts tokens and money, and keeps a permanent record of every conversation.

- **LLM gateway (`app/llm/`)** – One place that turns settings (provider name, model name, API key, endpoint, timeout) into a LangChain chat model. Five providers are supported: `groq`, `openai`, `gemini`, `self_hosted` (any OpenAI-compatible server such as vLLM) and `openrouter`. `LLMService` wraps a *primary* and an optional *secondary* (fallback) model. If the primary fails or times out, the secondary is tried. A simple circuit breaker stops calling a primary that keeps failing for a cooldown period.
- **Short-term memory (`app/memory/`)** – The last 2 user questions (and the assistant's plain-text answers) of a conversation are kept in Redis for 24 hours, so follow-up questions ("and last month?") work. Raw database results are never stored. The Redis key contains the client (tenant), the user, a hash of the user's branch rights and the conversation id, so memory can never leak between tenants, users or permission levels.
- **Logging (`app/logger/`)** – An abstract `Logger` interface with four implementations: colored console (the only one used in production), plain file, JSON lines, and a database logger (not wired in, and not working on SQL Server). Helpers in `redaction.py` turn sensitive text into a length + short hash so logs never contain raw prompts or ids.
- **Usage and cost (`app/usage/` + `config/model_pricing.json`)** – A LangChain callback collects the token counts that the provider reports for each LLM call during one turn. At the end of the turn a cost calculator multiplies them by prices from a JSON file and produces a per-turn total in USD (using `Decimal`, 8 decimals).
- **Metrics (`app/metrics/`)** – An in-memory counters/gauges/timings collector and a tiktoken-based token budget estimator. **They are only used by unit tests, not by the running application.** The real prompt-size limits are character-based and live in `app/agent/utils.py` and `app/agent/tool_output.py`.
- **Conversation log (`app/repositories/`, `app/models/conversation_*.py`, migrations 3 and 4)** – Every turn (question, sanitized answer, route, status, latency, tokens, cost, models) is appended to SQL Server table `dbo.conversation_turns` using a separate, INSERT-only database login. A read repository lets the API and Streamlit list "my previous chats" and open one chat, always filtered by (client id, user id).

## 2. File-by-file reference

### app/llm/__init__.py (23 lines)
**Purpose:** Package marker that re-exports `LLMFactory` and `LLMService`.

| Lines | Name | What it does |
|---|---|---|
| 1-15 | module docstring | Describes the package. |
| 17-18 | imports | Re-export `LLMFactory`, `LLMService`. |
| 20-23 | `__all__` | Public names. |

**Used by:** nobody imports the package-level names; callers import `app.llm.service` / `app.llm.factory` directly.
**Depends on:** `app/llm/factory.py`, `app/llm/service.py`.

### app/llm/factory.py (157 lines)
**Purpose:** Maps a provider name to a concrete LangChain `BaseChatModel` and caches the instance, so the same configuration reuses one client. Provider packages are imported lazily, so only the provider actually in use must be installed.

| Lines | Name | What it does |
|---|---|---|
| 1-22 | module docstring | Supported providers, caching, notes (API key is part of the cache key, never logged). |
| 29 | `@lru_cache(maxsize=20)` | Up to 20 distinct client configurations are kept in memory. |
| 30-121 | `_get_cached_client(provider, model_name, api_key, endpoint, temperature, streaming, timeout, max_retries)` | Builds the client. Provider name is lower-cased (45). |
| 47-55 | common kwargs | `temperature`, `streaming`; `timeout` and `max_retries` added only when not `None`. |
| 57-64 | `groq` branch | `langchain_groq.ChatGroq(api_key, model_name, ...)`. `endpoint` is ignored. |
| 66-74 | `openai` branch | `langchain_openai.ChatOpenAI(api_key, model, base_url=endpoint, ...)`. |
| 76-83 | `gemini` branch | `langchain_google_genai.ChatGoogleGenerativeAI(api_key, model, ...)`. `endpoint` is ignored. |
| 85-104 | `self_hosted` branch | `ChatOpenAI` pointed at an OpenAI-compatible server. Default endpoint `http://localhost:8000/v1` if none (90-91); strips trailing `/` and `/chat/completions` (94-97); uses a dummy key if none (100). |
| 106-118 | `openrouter` branch | `ChatOpenAI` with fixed `base_url="https://openrouter.ai/api/v1"` (112) and `HTTP-Referer` / `X-Title` headers (113-116). `endpoint` is ignored. |
| 120-121 | else | `ValueError("Unsupported LLM provider: ...")`. |
| 124-157 | `class LLMFactory` | Public facade. |
| 127-157 | `LLMFactory.create_client(...)` (static) | Thin wrapper that calls `_get_cached_client` with the same arguments. |

**Used by:** `app/llm/service.py:99-107,120-128` (primary/secondary), `app/agent/nodes/intent_classifier_node.py:84-93` (classifier client).
**Depends on:** `langchain_core`, and lazily `langchain_groq`, `langchain_openai`, `langchain_google_genai`.

### app/llm/service.py (472 lines)
**Purpose:** `LLMService` is the gateway every executor node uses to call a model. It holds a primary and optional secondary client, applies timeouts, a process-wide circuit breaker and failover, and supports `invoke`, `ainvoke`, `stream`, `astream` and `bind_tools`.

| Lines | Name | What it does |
|---|---|---|
| 1-32 | module docstring | Behaviour summary and notes (breaker is class-level, not locked; messages are not logged). |
| 49-472 | `class LLMService` | The gateway. |
| 55-57 | `_primary_failure_count`, `_primary_last_failure_time` | **Class-level** circuit-breaker state shared by all instances in the process. |
| 59-134 | `__init__(primary_client, secondary_client, logger, primary_timeout, secondary_timeout, max_retries)` | Reads settings (80); default logger `ConsoleLogger("LLM_Service")` (81). Timeouts default to `PRIMARY_LLM_TIMEOUT` / `SECONDARY_LLM_TIMEOUT` (83-90); retries to `LLM_MAX_RETRIES` (91); breaker limits from `LLM_CIRCUIT_BREAKER_FAILURES` / `_COOLDOWN` (92-93). Primary built from `PRIMARY_LLM_*` settings with `streaming=True` (95-107). Secondary: injected, or a warning + `None` if `SECONDARY_LLM_PROVIDER`/`MODEL` empty (112-117), or built from `SECONDARY_LLM_*` (119-128); creation errors are logged and the secondary becomes `None` (129-134). |
| 138-146 | `is_primary_circuit_open(threshold=3, cooldown=60.0)` (classmethod) | True while failures ≥ threshold and less than `cooldown` seconds since the last failure. After the cooldown it returns False ("half-open": one trial call). |
| 148-152 | `record_primary_success()` | Resets counter and timestamp. |
| 154-158 | `record_primary_failure()` | Increments counter, stores `time.time()`. |
| 160-164 | `reset_circuit_breaker()` | Explicit reset (tests). |
| 168-177 | `bind_tools(tools, tool_choice=None)` | Binds LangChain tools to both clients (replaces the client attributes with bound runnables). |
| 179-206 | `_normalize_config(config)` (static) | If `config["configurable"]["presenter_callback"]` exists, makes sure it is in `config["callbacks"]` (handles list, callback manager, other iterables). |
| 210-249 | `invoke(messages, config, **kwargs)` | Sync call. If circuit open and a secondary exists → secondary directly (222-227). Else primary; success resets breaker (233); any exception records a failure and falls back (240-249). **No `asyncio.wait_for`**: relies on the client's own `timeout`. |
| 251-283 | `_invoke_secondary(...)` | No secondary → `RuntimeError` (259-265). Secondary failure → `RuntimeError("All LLM providers failed ...")` (276-283). |
| 287-342 | `ainvoke(...)` | Async call. Primary wrapped in `asyncio.wait_for(timeout=self.primary_timeout)` (308-311). `TimeoutError` (320-329) and other errors (331-342) record a failure and fall back. |
| 344-390 | `_ainvoke_secondary(...)` | Secondary wrapped in `asyncio.wait_for(timeout=self.secondary_timeout)` (362-365); timeout (372-382) or error (383-390) → `RuntimeError`. |
| 394-430 | `stream(...)` | Sync streaming. Fails over only if the primary failed **before yielding any chunk** (421-427); a mid-stream error is re-raised (428-430). |
| 434-472 | `astream(...)` | Async version of the same rule (461-472). |

**Used by:** `app/agent/executor_call.py:65` (all data executors: balance, ratio, trend, anomaly, comparison, validation, report orchestrator), `app/agent/nodes/date_resolver_node.py:56`, `tests/test_llm_service.py`.
**Depends on:** `app/config.py` (`get_settings`), `app/llm/factory.py`, `app/logger/base.py`, `app/logger/console.py`, `langchain_core`.

### app/logger/__init__.py (30 lines)
**Purpose:** Re-exports `Logger`, `ConsoleLogger`, `DatabaseLogger`, `FileLogger`, `JSONLogger`.

| Lines | Name | What it does |
|---|---|---|
| 1-16 | docstring | Package overview. |
| 18-22 | imports | Re-exports. |
| 24-30 | `__all__` | Public names. |

**Used by:** `app/validator/llm_output_validator` (imports from the package); others import submodules.
**Depends on:** the five logger modules.

### app/logger/base.py (57 lines)
**Purpose:** Abstract `Logger` interface. Components receive a `Logger` by dependency injection so the sink can be swapped.

| Lines | Name | What it does |
|---|---|---|
| 1-21 | docstring | Rule: never pass secrets or raw user content in `message`/`metadata`. |
| 27-57 | `class Logger(ABC)` | Interface. |
| 30-37 | `log(level, message, metadata=None)` | The one abstract method. |
| 39-41 / 43-45 / 47-49 / 51-53 / 55-57 | `debug` / `info` / `warning` / `error` / `critical` | Convenience methods that call `log` with the level name. |

**Used by:** all logger implementations; type of injected loggers in services, auth, memory, security, usage, LLM modules; `tests/test_security.py`.
**Depends on:** stdlib only.

### app/logger/console.py (73 lines)
**Purpose:** The production logger. Writes ANSI-colored lines `[time] [LEVEL] [name]: message | metadata={...}` to stdout.

| Lines | Name | What it does |
|---|---|---|
| 28-46 | `class ColoredFormatter(logging.Formatter)` | Adds a colored `loglevel` field. |
| 33-40 | `RESET`, `COLORS` | ANSI codes per level. |
| 42-46 | `format(record)` | Sets `record.loglevel` and formats. |
| 49-73 | `class ConsoleLogger(Logger)` | Console implementation. |
| 52-62 | `__init__(name="console_logger")` | Gets `logging.getLogger(name)`; attaches one stdout handler only if the logger has none (54); level DEBUG (62). |
| 64-73 | `log(level, message, metadata)` | Unknown level → INFO (71); metadata appended with `repr` (72). |

**Used by:** almost every module (default logger).
**Depends on:** `app/logger/base.py`.

### app/logger/db.py (69 lines)
**Purpose:** Database logger writing one row per call to a `logs` table through an injected DB-API connection. **Not wired into the app and not valid on SQL Server** (see section 4).

| Lines | Name | What it does |
|---|---|---|
| 27-69 | `class DatabaseLogger(Logger)` | Implementation. |
| 30-33 | `__init__(name, connection=None)` | Stores name and connection. |
| 35-38 | `connection` (property) | Returns the connection. |
| 40-69 | `log(...)` | No-op without a connection (47). Runs SQLite-style `CREATE TABLE IF NOT EXISTS logs (... AUTOINCREMENT ...)` (49-60) on **every** call, then `INSERT` with numeric level and raw `metadata` object (62-69). Never commits. |

**Used by:** package re-export only.
**Depends on:** `app/logger/base.py`.

### app/logger/file.py (60 lines)
**Purpose:** Plain-text file logger (default `logs/app.log`).

| Lines | Name | What it does |
|---|---|---|
| 27-60 | `class FileLogger(Logger)` | Implementation. |
| 30-44 | `__init__(name, file_path="logs/app.log")` | Logger named `file_logger_<path>` (34); creates parent dir and a UTF-8 `FileHandler` once (35-44). |
| 46-49 | `file_path` (property) | Target path. |
| 51-60 | `log(...)` | Same formatting rule as console. |

**Used by:** package re-export only.
**Depends on:** `app/logger/base.py`.

### app/logger/json.py (56 lines)
**Purpose:** JSON-lines logger (default `logs/app.json.log`).

| Lines | Name | What it does |
|---|---|---|
| 27-56 | `class JSONLogger(Logger)` | Implementation. |
| 30-34 | `__init__(name, file_path="logs/app.json.log")` | Creates parent dir. |
| 36-39 | `file_path` (property) | Target path. |
| 41-56 | `log(...)` | Builds `{timestamp (UTC ISO), level, name, message, metadata}` (48-54) and appends one line, opening the file per call (55-56). Non-JSON-serializable metadata raises `TypeError`. |

**Used by:** package re-export only.
**Depends on:** `app/logger/base.py`.

### app/logger/redaction.py (32 lines)
**Purpose:** Helpers that keep sensitive values out of logs.

| Lines | Name | What it does |
|---|---|---|
| 22 | `DIGEST_CHARS = 12` | Length of the fingerprint. |
| 25-27 | `fingerprint(value)` | First 12 hex chars of SHA-256 (unsalted). For correlating log lines, not anonymisation. |
| 30-32 | `describe_text(text)` | Returns `{"chars": len, "sha256": fingerprint}`, never the content. |

**Used by:** `app/memory/redis_memory.py` (thread ids), `app/security/pipeline.py:77,84-85` (user input), `tests/test_memory_isolation.py`.
**Depends on:** stdlib `hashlib`.

### app/memory/__init__.py (23 lines)
**Purpose:** Re-exports `ShortTermMemory` and `RedisShortTermMemory`. Importing any `app.memory.*` submodule runs this file, which imports `redis` and `langchain_core`.

| Lines | Name | What it does |
|---|---|---|
| 1-18 | docstring | Package overview. |
| 20-21 | imports | Re-exports. |
| 23 | `__all__` | Public names. |

**Used by:** nobody imports package-level names. **Depends on:** `base.py`, `redis_memory.py`.

### app/memory/base.py (51 lines)
**Purpose:** Abstract `ShortTermMemory` interface (load / save / clear one thread). The thread id is opaque here; isolation comes from how the id is built (`thread_key.py`).

| Lines | Name | What it does |
|---|---|---|
| 26-51 | `class ShortTermMemory(ABC)` | Interface. |
| 32-37 | `load(thread_id) -> list` | Return pruned history. |
| 39-45 | `save(thread_id, messages)` | Save and prune (window + drop bulky payloads). |
| 47-51 | `clear(thread_id)` | Wipe a thread. |

**Used by:** `app/memory/redis_memory.py`. **Depends on:** stdlib only.

### app/memory/redis_client.py (65 lines)
**Purpose:** One shared Redis client per process with short timeouts, plus the startup safety check on `REDIS_URL`.

| Lines | Name | What it does |
|---|---|---|
| 33 | `logger` | `ConsoleLogger("Redis_Client")`. |
| 35-37 | `DEVELOPMENT_ENV`, `TLS_SCHEME`, `SOCKET_TIMEOUT_SECONDS = 2.0` | Constants. |
| 40-41 | `RedisConfigurationError` | Raised when Redis is configured unsafely. |
| 44-54 | `validate_redis_settings(settings)` | Skipped when `APP_ENV` is `development` (46-47). Otherwise requires a password in the URL (49-52) and only *warns* if the scheme is not `rediss` (53-54). URL is never logged. |
| 57-65 | `get_redis_client()` (`@lru_cache`) | `redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=2.0, socket_timeout=2.0)`. |

**Used by:** `app/memory/redis_memory.py:60`, `app/api/main.py:156` (startup check), `app/auth/factory`, `app/auth/throttle` (same client), `tests/test_memory_isolation.py`.
**Depends on:** `app/config.py`, `app/logger/console.py`, `redis`.

### app/memory/redis_memory.py (147 lines)
**Purpose:** Redis implementation of short-term memory: a JSON list of LangChain message dicts under `memory:short_term:<thread_id>` with a TTL.

| Lines | Name | What it does |
|---|---|---|
| 48 | commented-out module logger | Leftover; the instance logger is used. |
| 51-147 | `class RedisShortTermMemory(ShortTermMemory)` | Implementation. |
| 58-64 | `__init__(logger=None, client=None)` | Client defaults to `get_redis_client()` (60); `window_size = SHORT_TERM_MEMORY_WINDOW` (61); `ttl = SHORT_TERM_MEMORY_TTL_SECONDS` (62); logger `ConsoleLogger("REDIS_MEMORY")` (64). |
| 66-70 | `_get_key(thread_id)` | Rejects empty/blank id with `ValueError` (68-69); returns `memory:short_term:{thread_id}` (70). |
| 72-80 | `_get_prune_messages(messages)` | Walks backwards; returns the slice that starts at the N-th most recent `HumanMessage` (N = window). Fewer than N → all messages. |
| 82-98 | `load(thread_id)` | `GET` key → `json.loads` → `messages_from_dict`. Empty → `[]`. Any error → logged with fingerprint, returns `[]` (fail-open to "no memory"). |
| 100-136 | `save(thread_id, messages)` | Prune to window (108); keep only `HumanMessage` and `AIMessage` **without** `tool_calls` (113-119; drops `ToolMessage`s and tool-calling AI messages); serialise with `message_to_dict` (122); `SET key value EX ttl` (124). Errors are logged and swallowed (133-136). |
| 138-147 | `clear(thread_id)` | `DEL key`; errors logged and swallowed. |

**Used by:** `app/agent/nodes/load_memory_node.py:54`, `app/agent/nodes/save_memory_node.py:47`, `tests/test_memory_isolation.py`.
**Depends on:** `app/config.py`, `app/logger/*`, `app/logger/redaction.py`, `app/memory/base.py`, `app/memory/redis_client.py`, `langchain_core.messages`.

### app/memory/thread_key.py (61 lines)
**Purpose:** Builds the tenant/user/scope/conversation memory thread id.

| Lines | Name | What it does |
|---|---|---|
| 27 | `FINGERPRINT_CHARS = 16` | Scope hash length. |
| 28-29 | `_ALL_BRANCHES_MARKER = "ALL"`, `_BRANCH_LIST_MARKER = "BRANCHES"` | Canonical scope prefixes. |
| 32-42 | `scope_fingerprint(all_branches, branches)` | `"ALL"` or `"BRANCHES:<sorted,unique,comma-joined>"` → first 16 hex chars of SHA-256. |
| 45-61 | `build_thread_id(client_id, user_id, scope, conversation_id)` | Requires non-empty user, scope, conversation (52-53; client may be empty for the legacy demo). Returns `client_<c>:user_<u>:scope_<s>:conv_<id>` with every part percent-encoded (`quote(..., safe='')`), so `:` can never appear inside a part (no collisions). |

**Used by:** `app/agent/turn_config.py:56-58`, `tests/test_memory_isolation.py`.
**Depends on:** stdlib `hashlib`, `urllib.parse`.

### app/metrics/__init__.py (29 lines)
**Purpose:** Re-exports `MetricsCollector`, `TelemetrySummary`, `TimingStats`, `TokenUsageRecord`, `TokenBudgetService`. In-memory only.

| Lines | Name | What it does |
|---|---|---|
| 19-21 | imports | Re-exports. |
| 23-29 | `__all__` | Public names. |

**Used by:** `tests/test_metrics.py` only. **Depends on:** the three metrics modules.

### app/metrics/collector.py (127 lines)
**Purpose:** In-memory counters, gauges and timing samples, plus a summary with host CPU/RAM from `psutil`.

| Lines | Name | What it does |
|---|---|---|
| 32-127 | `class MetricsCollector` | Collector (plain dicts, no lock). |
| 35-38 | `__init__` | `_counters`, `_gauges`, `_timings`. |
| 40-42 | `record(name, value)` | Set a gauge. |
| 44-46 | `increment(counter, amount=1)` | Add to a counter. |
| 48-52 | `timing(name, duration_ms)` | Append a timing sample. |
| 54-62 | `measure_timing(name)` (context manager) | Times a block with `perf_counter`. |
| 64-71 | `getSummary()` | Returns `TelemetrySummary(counters, gauges, rates, timings)`. |
| 74-85 | `_compute_system_gauges()` | Recorded gauges + `cpu_usage_percent`, `memory_usage_mb`, `memory_usage_percent`. |
| 87-101 | `_compute_rates()` | `cache_hit_rate = cache_hit/(cache_hit+cache_miss)`, `error_rate = error_count/request_count`; 0.0 when the denominator is 0; rounded to 4 places. |
| 103-127 | `_compute_timing_stats()` | Per timing: count, min, max, avg, P95 (index `int(n*0.95)`, clamped), rounded to 2 places. |

**Used by:** `tests/test_metrics.py` only. **Depends on:** `app/metrics/models.py`, `psutil`.

### app/metrics/models.py (68 lines)
**Purpose:** Telemetry dataclasses.

| Lines | Name | What it does |
|---|---|---|
| 21-29 | `TimingStats` (frozen) | count, min_ms, max_ms, avg_ms, p95_ms. |
| 32-39 | `TokenUsageRecord` (frozen) | input/output/total tokens, model_name. Not used anywhere in `app/`. |
| 42-68 | `TelemetrySummary` | counters, gauges, rates, timings. |
| 51-55 | `__getitem__` | `summary["counters"]` style access; `KeyError` otherwise. |
| 57-59 | `__contains__` | `"gauges" in summary`. |
| 61-68 | `to_dict()` | Plain dict. |

**Used by:** `app/metrics/collector.py`, package re-export. **Depends on:** stdlib only.

### app/metrics/token_budget.py (100 lines)
**Purpose:** Local token estimation with tiktoken and a cumulative budget check. Independent of the provider-reported usage in `app/usage/`.

| Lines | Name | What it does |
|---|---|---|
| 26-100 | `class TokenBudgetService` | Service. |
| 29-32 | `__init__(max_token_budget=None)` | `None` = unlimited. |
| 34-47 | `total_input_tokens`, `total_output_tokens`, `total_tokens` (properties) | Running totals. |
| 49-58 | `estimate_tokens(text, model_encoding="cl100k_base")` | tiktoken count; on any error ~`len(text)//4` (min 1). Empty → 0. |
| 60-78 | `track_usage(input_text, output_text, ...)` | Estimates both, adds to totals, returns a dict. |
| 80-85 | `check_budget(estimated_tokens)` | True if unlimited or `current + estimated <= max`. |
| 87-100 | `get_langsmith_metadata(...)` | Calls `track_usage` (so it also mutates totals) and returns `ls_provider`, `ls_model_name`, `token_usage`, `cumulative_total_tokens`. |

**Used by:** `tests/test_metrics.py` only. **Depends on:** `tiktoken`.

### app/usage/__init__.py (30 lines)
**Purpose:** Re-exports `UsageCallbackHandler`, `LLMCallUsage`, `LLMCallCost`, `TurnCost`, `PricingTable`, `ModelPrice`, `CostCalculator`.

| Lines | Name | What it does |
|---|---|---|
| 18-20 | imports | Re-exports. |
| 22-30 | `__all__` | Public names. |

**Used by:** no importer of package names. **Depends on:** the usage submodules.

### app/usage/callback.py (116 lines)
**Purpose:** LangChain callback, one per request, that records provider-reported token usage and model name for every LLM call in the turn. Pure observer: never changes LLM behaviour and never reads prompt/response text.

| Lines | Name | What it does |
|---|---|---|
| 40 | `MODEL_METADATA_KEYS = ("model_name", "model")` | Keys searched for the model name. |
| 43-116 | `class UsageCallbackHandler(BaseCallbackHandler)` | Collector. |
| 50 | `run_inline = True` | Usage is recorded before the next graph node starts. |
| 52-56 | `__init__(logger=None)` | Empty list + `threading.Lock`; logger `ConsoleLogger("USAGE_CALLBACK")`. |
| 58-62 | `calls` (property) | Thread-safe tuple snapshot, call order. |
| 64-72 | `on_llm_end(response, **kwargs)` | Extracts usage; any exception is logged and ignored (68-70). |
| 74-89 | `_extract_usage(response)` | Reads `usage_metadata` of the first generation's message; missing → warning + `LLMCallUsage(model, 0, 0, usage_reported=False)` (79-83); else input/output tokens (85-89). |
| 91-95 | `_first_message(response)` | First generation's `message` or `None`. |
| 97-107 | `_extract_model(response, message)` | Looks in `message.response_metadata` then `response.llm_output` for `model_name`/`model`; else `"unknown"`. |
| 109-116 | `_collapse_repeats(name)` | Fixes streaming artefact where a model name is concatenated with itself (e.g. `"gpt-4o-minigpt-4o-mini"` → `"gpt-4o-mini"`). |

**Used by:** `app/agent/turn_config.py:36,60,65`, `app/api/main.py:324`, `streamlit_app.py`, tests `test_usage_and_cost.py`, `test_tenancy.py`, `test_memory_isolation.py`.
**Depends on:** `app/logger/*`, `app/usage/models.py`, `langchain_core`.

### app/usage/factory.py (29 lines)
**Purpose:** Builds the `CostCalculator` from the pricing file named in settings.

| Lines | Name | What it does |
|---|---|---|
| 21 | `PROJECT_ROOT` | Repo root (two parents up from this file). |
| 24-29 | `create_cost_calculator()` | `MODEL_PRICING_FILE` (default `config/model_pricing.json`); relative paths resolved against `PROJECT_ROOT`; returns `CostCalculator(PricingTable.from_file(path))`. |

**Used by:** `app/agent/graph.py:236`. **Depends on:** `app/config.py`, `app/usage/pricing.py`.

### app/usage/models.py (72 lines)
**Purpose:** Frozen dataclasses for usage and cost. Costs are `Decimal`.

| Lines | Name | What it does |
|---|---|---|
| 24 | `UNKNOWN_MODEL_NAME = "unknown"` | Sentinel when no model name is reported. |
| 27-39 | `LLMCallUsage` | model, input_tokens, output_tokens, usage_reported (default True); `total_tokens` property (36-39). |
| 42-48 | `LLMCallCost` | usage, cost_usd, priced. |
| 51-72 | `TurnCost` | calls, input_tokens, output_tokens, total_cost_usd, pricing_version; `total_tokens` (61-64); `models_used` distinct names in first-use order (66-72). |

**Used by:** `callback.py`, `pricing.py`, `app/models/conversation_turn.py`, tests. **Depends on:** stdlib.

### app/usage/pricing.py (133 lines)
**Purpose:** Loads model prices (USD per 1,000,000 tokens) from JSON and prices a turn.

| Lines | Name | What it does |
|---|---|---|
| 38 | `TOKENS_PER_MILLION = Decimal(1_000_000)` | Divisor. |
| 39 | `COST_PRECISION = Decimal("0.00000001")` | Matches `DECIMAL(18,8)` in the DB. |
| 40 | `UNVERSIONED = "unversioned"` | Default pricing version. |
| 43-48 | `ModelPrice` (frozen) | `input_per_million`, `output_per_million` (Decimal). |
| 51-96 | `class PricingTable` | Price lookup. |
| 58-61 | `__init__(prices, version)` | Stores dict and version. |
| 63-86 | `from_file(path, logger=None)` (classmethod) | Parses JSON; values converted via `Decimal(str(...))`. Any `OSError/ValueError/KeyError/ArithmeticError` → error log and an **empty** table (all costs 0) (81-86). |
| 88-96 | `lookup(model)` | 1) exact name, 2) name after the last `/` (strips `provider/`), 3) the longest configured key that is a prefix of the bare name. Else `None`. |
| 99-133 | `class CostCalculator` | Turn pricing. |
| 102-104 | `__init__(pricing, logger=None)` | Logger `ConsoleLogger("COST_CALCULATOR")`. |
| 106-119 | `calculate(usages)` | Prices every call; sums tokens and cost; total quantised to 8 decimals; returns `TurnCost` with `pricing_version`. |
| 121-133 | `_price_call(usage)` | Unknown model → warning + cost 0, `priced=False` (123-128). Else `(in*in_price + out*out_price)/1,000,000` (129-133). |

**Used by:** `app/usage/factory.py`, `app/agent/graph.py`, `app/agent/nodes/persist_conversation_node.py:129`, tests.
**Depends on:** `app/logger/*`, `app/usage/models.py`.

### config/model_pricing.json (7 lines)
**Purpose:** External price list.

| Lines | Name | What it does |
|---|---|---|
| 2 | `version` | `"list-price-2026-10-26-unverified"`; stored on every turn row as `pricing_version`. |
| 3 | `_comment` | Explains units; says prices are unverified test values and `version` must be bumped on change. |
| 4-6 | `models` | Only `gpt-4o-mini` (input 0.15, output 0.60 USD per million). |

**Used by:** `app/usage/factory.py` via `MODEL_PRICING_FILE`. **Depends on:** nothing.

### app/repositories/__init__.py (23 lines)
**Purpose:** Re-exports `ConversationLogRepository` and `ConversationLogWriteError`.

| Lines | Name | What it does |
|---|---|---|
| 18-21 | imports | Re-exports. |
| 23 | `__all__` | Public names. |

**Used by:** nobody (callers import submodules). **Depends on:** `conversation_repository.py`.

### app/repositories/conversation_history_repository.py (63 lines)
**Purpose:** Read-side interface for "my previous chats". Every method is scoped to one `ConversationOwner` (client id + user id).

| Lines | Name | What it does |
|---|---|---|
| 32-33 | `ConversationHistoryReadError` | Raised when a read fails. |
| 36-63 | `class ConversationHistoryRepository(ABC)` | Interface. |
| 43-53 | `list_conversations(owner, limit, before)` | Chat conversations (quick questions excluded), newest activity first; `before` is an aware UTC cursor. |
| 55-63 | `get_turns(owner, conversation_id)` | All turns, oldest first; empty if not this owner's. |

**Used by:** SQL Server implementation, `app/repositories/factory.py`, `app/services/conversation_history_service.py`, `app/api/main.py:92,293,310`, tests.
**Depends on:** `app/models/conversation_history.py`.

### app/repositories/conversation_repository.py (38 lines)
**Purpose:** Write-side interface for the append-only conversation log.

| Lines | Name | What it does |
|---|---|---|
| 25-26 | `ConversationLogWriteError` | Raised when a turn cannot be stored. |
| 29-38 | `class ConversationLogRepository(ABC)` | Interface. |
| 32-38 | `add(record)` | Persist one `ConversationTurnRecord`. |

**Used by:** SQL Server implementation, factory, `app/services/direct_turn_log_service.py`, `app/agent/graph.py`, `app/agent/nodes/persist_conversation_node.py`, tests.
**Depends on:** `app/models/conversation_turn.py`.

### app/repositories/factory.py (59 lines)
**Purpose:** Chooses and builds the repository implementations.

| Lines | Name | What it does |
|---|---|---|
| 41 | `logger` | `ConsoleLogger("Repository_Factory")`. |
| 44-54 | `create_conversation_log_repository()` | `None` if `CONVERSATION_LOG_ENABLED` is false (47-49) or if `create_audit_engine` raises `AuditCredentialsMissingError` (52-54, warning logged). Otherwise `SqlServerConversationRepository(create_audit_engine(settings))`. |
| 57-59 | `create_conversation_history_repository()` | `SqlServerConversationHistoryRepository(DatabaseService().engine)` – the regular **read** engine. |

**Used by:** `app/agent/graph.py:234`, `app/api/main.py:157,159`, `streamlit_app.py`.
**Depends on:** `app/config.py`, `app/logger/console.py`, both interfaces and implementations, `app/services/audit_database_service.py`, `app/services/database_service.py`.

### app/repositories/sqlserver_conversation_history_repository.py (164 lines)
**Purpose:** SQL Server implementation of the history read path. All values are bound parameters; the only interpolated text is the constant `_HAVING_BEFORE`.

| Lines | Name | What it does |
|---|---|---|
| 47-69 | `_LIST_CONVERSATIONS_SQL` | Inner query groups `dbo.conversation_turns` by `conversation_id` for `client_id = :client_id AND user_id = :user_id AND route NOT LIKE :quick_route_pattern` (56-57), computing `started_at`, `last_activity_at`, `turn_count`; optional `{having}` (59); `CROSS APPLY` picks the first user message of each conversation, again filtered by client and user (61-67); `TOP (:limit)` ordered by `last_activity_at DESC` (48, 68). SQL Server specific. |
| 70 | `_HAVING_BEFORE` | `HAVING MAX(created_at) < :before` (the cursor). |
| 72-79 | `_GET_TURNS_SQL` | `turn_id, user_message, assistant_response, status, created_at` for client + user + conversation, ordered by `created_at, turn_id`. |
| 82-84 | `_as_utc(value)` | Marks naive DATETIME2 as UTC. |
| 87-164 | `class SqlServerConversationHistoryRepository` | Implementation (needs SELECT only). |
| 90-91 | `__init__(engine)` | Stores engine. |
| 93-130 | `list_conversations(owner, limit, before)` | Params (101-106; pattern `quick_question:%`); adds HAVING and converts `before` to naive UTC (107-110); executes (113-115); `SQLAlchemyError` → `ConversationHistoryReadError` (116-119); maps rows to `ConversationSummary`, lower-casing the GUID (121-130). |
| 132-164 | `get_turns(owner, conversation_id)` | Executes `_GET_TURNS_SQL` (140-149); error → `ConversationHistoryReadError` (150-153); maps to `ConversationTurnView` with `TurnStatus(row.status)` (155-164). |

**Used by:** `app/repositories/factory.py:59`. **Depends on:** `app/models/conversation_history.py`, `app/models/conversation_turn.py`, the interface, `sqlalchemy`.

### app/repositories/sqlserver_conversation_repository.py (104 lines)
**Purpose:** SQL Server implementation of the log write path: one parameterised INSERT per turn in its own transaction.

| Lines | Name | What it does |
|---|---|---|
| 36-48 | `INSERT_TURN_SQL` | INSERT of 17 columns into `dbo.conversation_turns` (see section 3.9). |
| 51-104 | `class SqlServerConversationRepository` | Implementation (needs INSERT only). |
| 54-55 | `__init__(engine)` | Stores the audit engine. |
| 57-69 | `add(record)` | `with engine.begin()` → execute; `SQLAlchemyError` → `ConversationLogWriteError` (66-69). |
| 71-104 | `_to_params(record)` | Maps record to params: `status.value` (82), `created_at` made naive UTC (83), `models_used` as JSON array (89), `llm_calls` as JSON array of `{model, input_tokens, output_tokens, usage_reported, priced, cost_usd (string)}` (90-102). |

**Used by:** `app/repositories/factory.py:51`, `tests/test_conversation_log.py`. **Depends on:** `app/models/conversation_turn.py`, the interface, `sqlalchemy`.

### app/models/conversation_history.py (85 lines)
**Purpose:** Read-side data models for chat history.

| Lines | Name | What it does |
|---|---|---|
| 31 | `TITLE_MAX_LENGTH = 60` | Max title length. |
| 32 | `TITLE_ELLIPSIS = "…"` | Suffix for truncated titles. |
| 33 | `UNTITLED_CONVERSATION = "New conversation"` | Title when first message is blank. |
| 36-45 | `ConversationOwner` (frozen) | `client_id`, `user_id`. Empty client only for the legacy demo. |
| 48-66 | `ConversationSummary` (frozen) | conversation_id, first_message, started_at, last_activity_at, turn_count. |
| 58-66 | `title` (property) | Collapse whitespace; ≤ 60 chars as-is; else cut to 59 + `…`. |
| 69-77 | `ConversationTurnView` (frozen) | turn_id, user_message, assistant_response, status, created_at. |
| 80-85 | `ConversationPage` (frozen) | `items` and `next_before` cursor (`None` when no more pages). |

**Used by:** history repositories, `app/services/conversation_history_service.py`, `app/api/main.py:90,219-221`, `app/api/models`, `streamlit_app.py`, tests.
**Depends on:** `app/models/conversation_turn.py` (`TurnStatus`).

### app/models/conversation_turn.py (68 lines)
**Purpose:** The persisted turn record and its status.

| Lines | Name | What it does |
|---|---|---|
| 33 | `QUICK_QUESTION_ROUTE_PREFIX = "quick_question"` | Route prefix for fixed-SQL quick questions (no LLM). |
| 36-41 | `TurnStatus(StrEnum)` | `ok`, `security_blocked`, `error` (must match the DB CHECK constraint). |
| 44-68 | `ConversationTurnRecord` (frozen) | conversation_id, client_id, user_id, user_full_name, user_message, assistant_response, route, status, created_at (aware UTC, turn start), latency_ms, input_tokens, output_tokens, cost_usd, models_used, llm_calls, pricing_version. |
| 65-68 | `total_tokens` (property) | input + output. |

**Used by:** persist node, direct turn log service, repositories, history model, `app/api/main.py`, tests.
**Depends on:** `app/usage/models.py` (`LLMCallCost`).

### app/models/__init__.py (17 lines)
**Purpose:** Domain models package; re-exports only `QueryTag` from `app/models/tags.py` (15-17). The conversation models are imported by submodule path.

### database/migration/3_conversation_log.sql (48 lines)
**Purpose:** Creates `dbo.conversation_turns` (idempotent) and documents the INSERT-only login.

| Lines | Name | What it does |
|---|---|---|
| 7-37 | `IF OBJECT_ID(...) IS NULL ... CREATE TABLE` | Only creates if missing. |
| 10 | `turn_id BIGINT IDENTITY` PK | Row id. |
| 11-16 | `conversation_id UNIQUEIDENTIFIER`, `user_id NVARCHAR(100)`, `user_full_name NVARCHAR(200)`, `user_message`/`assistant_response NVARCHAR(MAX)`, `route NVARCHAR(100)` | Content columns. |
| 17-18 | `status VARCHAR(20)` + `CK_conversation_turns_status` | Only `ok`/`security_blocked`/`error`. |
| 19-24 | `created_at DATETIME2(3)`, `latency_ms`, `input_tokens`, `output_tokens`, `total_tokens`, `cost_usd DECIMAL(18,8)` | Timing and cost. |
| 25-26 | `models_used`, `llm_calls NVARCHAR(MAX)` with `ISJSON` checks | JSON text. |
| 27 | `pricing_version NVARCHAR(100)` | Price list version. |
| 30-35 | `IX_conversation_turns_user_created`, `IX_conversation_turns_conversation_created` | Original indexes (dropped by migration 4). |
| 39-48 | comment | Example `CREATE LOGIN/USER` and `GRANT INSERT ON dbo.conversation_turns` for `infinity_audit_writer`; then set `SQL_AUDIT_USER`/`SQL_AUDIT_PASSWORD`. |

### database/migration/4_conversation_log_client.sql (77 lines)
**Purpose:** Makes the log tenant-aware. Idempotent. Must be run **before** deploying the code that writes `client_id`.

| Lines | Name | What it does |
|---|---|---|
| 1-15 | header | Why and run order; needs ALTER rights (DBA). |
| 17-25 | add column | `client_id VARCHAR(64) NOT NULL DEFAULT ''` (constraint `DF_conversation_turns_client_id`). |
| 27-38 | `IX_conversation_turns_client_user_created` | `(client_id, user_id, created_at DESC) INCLUDE (conversation_id, route)` – list my chats. |
| 40-49 | `IX_conversation_turns_client_user_conversation` | `(client_id, user_id, conversation_id, created_at)` – open one chat. |
| 51-67 | drop old indexes | Drops the two indexes from migration 3. |
| 69-77 | optional backfill (comment) | Manual `UPDATE ... SET client_id = '<id>' WHERE client_id = ''` only if all old rows belong to one client. |

## 3. How each feature is implemented

### 3.1 Creating an LLM from settings; supported providers
1. Settings (`app/config.py`, loaded from environment / `.env` by pydantic-settings) define four model roles:
   - Primary: `PRIMARY_LLM_PROVIDER/MODEL/API_KEY/ENDPOINT` (`app/config.py:84-88`).
   - Secondary (fallback): `SECONDARY_LLM_*` (`app/config.py:90-95`); empty provider or model = no fallback.
   - Presenter: `PRESENTER_LLM_*` (`app/config.py:97-100`, default `openrouter` / `gpt-4o-mini`).
   - Classifier: `CLASSIFIER_LLM_*` (`app/config.py:102-105`, default `openrouter` / `gpt-4o-mini`).
2. `LLMService.__init__` (`app/llm/service.py:95-134`) calls `LLMFactory.create_client(...)` (`app/llm/factory.py:127-157`) for primary and secondary with `streaming=True`, the role's timeout and `LLM_MAX_RETRIES`.
3. `_get_cached_client` (`app/llm/factory.py:30-121`) picks the provider branch. Supported values (case-insensitive): `groq`, `openai`, `gemini`, `self_hosted`, `openrouter`. Anything else → `ValueError` (`factory.py:120-121`).
4. Clients are memoised by all arguments (`factory.py:29`), so creating `LLMService()` many times per turn does not create new HTTP clients. Note the API key is part of the cache key (kept in memory only).
5. Only `openai` and `self_hosted` use `*_ENDPOINT`. `openrouter` always uses `https://openrouter.ai/api/v1` (`factory.py:112`); `groq` and `gemini` ignore the endpoint.

### 3.2 Primary → secondary fallback, circuit breaker and timeouts
- **Settings** (`app/config.py:196-203`): `PRIMARY_LLM_TIMEOUT=15.0`, `REPORT_LLM_TIMEOUT=45.0`, `SECONDARY_LLM_TIMEOUT=30.0`, `LLM_MAX_RETRIES=2`, `LLM_CIRCUIT_BREAKER_FAILURES=3`, `LLM_CIRCUIT_BREAKER_COOLDOWN=60.0`.
- **Two layers of timeout:**
  1. The client itself is created with `timeout=` (HTTP timeout) and `max_retries=` (`service.py:105-106,126-127` → `factory.py:52-55`). This is the only timeout for the sync `invoke` and the streaming methods.
  2. Async `ainvoke` additionally wraps the call in `asyncio.wait_for` (`service.py:308-311` primary, `362-365` secondary).
- **Flow of `ainvoke`** (`service.py:287-342`):
  1. `_normalize_config` (179-206).
  2. If the breaker is open **and** a secondary exists → go straight to the secondary (299-304).
  3. Else call primary with timeout. Success → `record_primary_success()` (313).
  4. `TimeoutError` or any exception → `record_primary_failure()` and `_ainvoke_secondary` (320-342).
  5. Secondary missing → `RuntimeError` (352-358). Secondary timeout/error → `RuntimeError("All LLM providers failed...")` (372-390).
- **Sync `invoke`** follows the same pattern (`service.py:210-283`).
- **Streaming** (`stream` 394-430, `astream` 434-472): fail over only if the primary failed before the first chunk; once text has been streamed, an error is re-raised (no mixing of two models' output).
- **Circuit breaker** (`service.py:55-57,138-164`): counts *consecutive* primary failures in class variables. When `count >= 3` and the last failure was less than 60 s ago, calls skip the primary. After 60 s the next call tries the primary again (half-open); success resets the counter, failure sets a new timestamp and the circuit stays open for another 60 s. If there is no secondary, the primary is still tried even when the circuit is "open" (condition at 222/299/406/446 requires `self.secondary_client`).
- Errors and durations are logged; message content is never logged.

### 3.3 Which model role is used where
| Role | Where it is created / used | Timeout | Failover? |
|---|---|---|---|
| Primary (+ secondary fallback) | `LLMService` in `app/agent/executor_call.py:65` (`prepare_executor_call`, `52-71`), used by balance, ratio, trend, anomaly, comparison, validation executors and the report orchestrator; and in `app/agent/nodes/date_resolver_node.py:56` | `PRIMARY_LLM_TIMEOUT` / `SECONDARY_LLM_TIMEOUT` | Yes |
| Report (primary model, longer timeout) | `app/agent/nodes/report_orchestrator_node.py:74-81` passes `primary_timeout=REPORT_LLM_TIMEOUT` to `prepare_executor_call`. Same primary model, only the timeout differs. | 45 s primary | Yes (secondary keeps `SECONDARY_LLM_TIMEOUT`) |
| Classifier | `_get_classifier_client()` at `app/agent/nodes/intent_classifier_node.py:84-93` calls `LLMFactory.create_client` directly with `CLASSIFIER_LLM_*`, temperature 0, `timeout=PRIMARY_LLM_TIMEOUT`. Invoked at `:114` (sync) and `:150-153` (async, with `asyncio.wait_for`). | `PRIMARY_LLM_TIMEOUT` | **No** – not wrapped in `LLMService`. On any error the node defaults to route `balance_executor` (`:127-133`, `:166-172`). |
| Presenter | `PRESENTER_LLM_*` settings exist (`app/config.py:97-100`) but **no code reads them** (checked with grep across `app/` and `streamlit_app.py`). `LLMService._normalize_config` still supports a `presenter_callback` in the run config (`service.py:179-206`), but nothing sets it today. | – | – |

Executors also bind tools on every call (`executor_call.py:66` → `service.py:168-177`).

### 3.4 Short-term memory (Redis)
- **Key format:** `memory:short_term:<thread_id>` (`app/memory/redis_memory.py:70`), where `thread_id = client_<c>:user_<u>:scope_<s>:conv_<conversation_id>` (`app/memory/thread_key.py:45-61`), each part percent-encoded. `<s>` = first 16 hex chars of SHA-256 of `"ALL"` or `"BRANCHES:<sorted branch codes>"` (`thread_key.py:32-42`).
- **Where the thread id is built:** `build_turn_config` in `app/agent/turn_config.py:39-75` (thread id at 56-58), called by `app/api/main.py:330-338` with values from the verified token (client id, user id, allowed branches, all-branches flag) and by `streamlit_app.py`.
- **Load:** first graph node `load_memory_node` (`app/agent/nodes/load_memory_node.py:41-80`; note it logs user id and branches at 71-77): if a thread id exists, `RedisShortTermMemory().load` (54); otherwise run stateless (55-57). History + new `HumanMessage` become `state["messages"]` (62-66).
- **Save:** last node before END, `save_memory_node` (`app/agent/nodes/save_memory_node.py:37-49`). If the turn was a security violation or the answer was not grounded (`answer_grounded is False`), the current question and everything after it are removed before saving (45-46, helper `messages_before_current_turn` 52-57), so blocked or unproven answers are not remembered.
- **What is stored:** only `HumanMessage`s and `AIMessage`s **without** tool calls (`redis_memory.py:113-119`), serialised with LangChain `message_to_dict` as a JSON list (122-124). Tool results (raw database rows) are never stored.
- **Window:** `SHORT_TERM_MEMORY_WINDOW = 2` (`app/config.py:267`) = the last 2 human questions plus what followed them (`redis_memory.py:72-80`). Executors additionally prune prompts to `HISTORY_TURNS = 2` (`app/agent/executor_call.py:40,69`).
- **TTL:** `SHORT_TERM_MEMORY_TTL_SECONDS = 86400` (24 h, `app/config.py:266`), set with `SET ... EX` on every save (`redis_memory.py:124`), so the TTL restarts on each turn.
- **Isolation:** different client, user, branch scope or conversation → different key. A user whose branch rights change gets a new scope hash and therefore an empty memory. Empty thread id → `ValueError` (`redis_memory.py:68-69`). Thread ids are logged only as `fingerprint(...)`.
- **Failure behaviour:** load errors → empty history; save/clear errors are logged and swallowed (`redis_memory.py:94-98,133-136,144-147`). Redis connect/read timeout is 2 s (`redis_client.py:37,60-65`).
- **Startup safety:** `validate_redis_settings` (`redis_client.py:44-54`) is called at `app/api/main.py:156`: outside `APP_ENV=development` the URL must contain a password; non-TLS only warns.

### 3.5 Logging
- **Interface:** `Logger.log(level, message, metadata)` (`app/logger/base.py:30-37`) plus level helpers.
- **In use:** `ConsoleLogger` (`app/logger/console.py:49-73`), stdout, DEBUG level, one handler per logger name. Each module creates its own named instance (e.g. `"LLM_Service"`, `"REDIS_MEMORY"`, `"USAGE_CALLBACK"`, `"COST_CALCULATOR"`, `"Repository_Factory"`).
- **Available but not wired:** `FileLogger` (`file.py`), `JSONLogger` (`json.py`), `DatabaseLogger` (`db.py`). To use one, inject it through the `logger=` parameter that most classes accept (e.g. `LLMService(logger=...)`, `RedisShortTermMemory(logger=...)`, `UsageCallbackHandler(logger=...)`, `CostCalculator(..., logger=...)`).
- **Redaction:** `fingerprint` and `describe_text` (`app/logger/redaction.py:25-32`). Used for memory thread ids (`redis_memory.py:91,96,129,135,143,146`) and for user input in the security pipeline (`app/security/pipeline.py:77,84-85`). The LLM gateway never logs prompts or answers; the usage callback never reads text; the audit engine logs only server and database name (`app/services/audit_database_service.py:50-53`); the Redis URL is never logged.
- **DB logger:** see section 4 – it is not production-ready.

### 3.6 Token budget / prompt size limits
- **What actually runs** (character-based, in the agent layer):
  - `MAX_TOOL_RESULT_ROWS = 30`, `MAX_TOOL_RESULT_CHARS = 12000` (`app/config.py:189-192`) – applied to every tool result by `limit_tool_output` (`app/agent/tool_output.py:84`) at `app/agent/nodes/tool_execution_node.py:124-127`.
  - `MAX_PROMPT_CHARS = 200000` (`app/config.py:193-194`) – `prune_messages` (`app/agent/utils.py:55-67`) keeps the last N human turns, then `fit_to_budget` (`app/agent/utils.py:34-52`) replaces the oldest `ToolMessage` contents with `"[An earlier tool result was removed to fit the size limit.]"` until the total fits. Messages are never removed, so tool-call/answer pairs stay valid.
  - `MAX_CHAT_MESSAGE_CHARS = 2000` (`app/config.py:176`) – max user message length (HTTP 422).
  - Tool call caps: `MAX_TOOL_CALLS_PER_TURN = 5`, `MAX_TOTAL_TOOL_CALLS = 6` (`app/config.py:186-188`).
- **`TokenBudgetService`** (`app/metrics/token_budget.py`) estimates tokens with tiktoken and checks a budget, but **no production code uses it**.

### 3.7 Usage and cost tracking per turn
1. Per request a fresh `UsageCallbackHandler()` is created (`app/api/main.py:324`; also `streamlit_app.py`).
2. `build_turn_config` puts it in `config["callbacks"]` (`app/agent/turn_config.py:60`) and in `configurable[USAGE_COLLECTOR_KEY]` (`:65`). It also stores `TURN_STARTED_AT_KEY = now(UTC)` (`:64`).
3. Because callbacks propagate through LangGraph, every LLM call in the turn (classifier, date resolver, executors, primary or secondary) triggers `on_llm_end` (`app/usage/callback.py:64-72`), which appends an `LLMCallUsage(model, input_tokens, output_tokens, usage_reported)` (`:74-89`). Provider without usage metadata → zero tokens, `usage_reported=False`.
4. At the end of the graph `persist_conversation_node` (`app/agent/nodes/persist_conversation_node.py:107-117`) calls `_build_record` (`:122-152`), which runs `cost_calculator.calculate(collector.calls)` (`:128-129`).
5. `CostCalculator.calculate` (`app/usage/pricing.py:106-119`) looks up each model in the table loaded from `config/model_pricing.json` (`app/usage/factory.py:24-29`, built once in `app/agent/graph.py:235-236`), computes `(in × in_price + out × out_price) / 1,000,000`, sums and rounds to 8 decimals. Unknown model → 0 and `priced=False`.
6. The resulting `TurnCost` fills `input_tokens`, `output_tokens`, `cost_usd`, `models_used`, `llm_calls`, `pricing_version` of the `ConversationTurnRecord` (`persist_conversation_node.py:146-151`) and is written to `dbo.conversation_turns` (section 3.8). Quick questions and failed turns are written with 0 tokens, 0 cost and `pricing_version = "n/a"` (`app/services/direct_turn_log_service.py:36,125-130`).

### 3.8 Conversation log write path
1. **Startup:** `app/api/main.py:157` calls `create_conversation_log_repository()` (`app/repositories/factory.py:44-54`). It returns `None` (persistence off) when `CONVERSATION_LOG_ENABLED=false` (`app/config.py:226`) or when `SQL_AUDIT_USER`/`SQL_AUDIT_PASSWORD` (`app/config.py:224-225`) are missing. Otherwise it builds the **audit engine** (`app/services/audit_database_service.py:34-54`): SQL authentication with the audit login only, never Windows auth and never the read login, `pool_pre_ping=True`, connect timeout `DB_CONNECT_TIMEOUT_SECONDS`.
2. The same repository is passed to `build_graph` (`app/api/main.py:160` → `app/agent/graph.py:224-236`) and to `DirectTurnLogService` (`app/api/main.py:158`).
3. **Graph turns:** `persist_conversation_node` runs after output handling and before `save_memory_node` (`app/agent/graph.py:291-292,324-326`). It builds the record (`persist_conversation_node.py:122-152`):
   - `status`: `security_blocked` if `security_violation`; `error` if `tool_retries >= MAX_TOOL_RETRIES`; else `ok` (`:75-81`).
   - `user_message`: last human message; replaced by `"[withheld: blocked by input security policy]"` when the *input* was blocked (no `route` yet) (`:62,84-93`).
   - `assistant_response` = `state["final_output"]` (already sanitised), `route` = `state["route"]`.
   - `created_at` = turn start; `latency_ms` = now − start (`:131-145`).
   - client id / user id / full name from `state["user_context"]` or the config (`:127,137-139`).
4. **Quick questions and failed requests** bypass the graph: `DirectTurnLogService.log_quick_question` (route `quick_question:<suffix>`, `app/services/direct_turn_log_service.py:54-75`) and `log_failed_turn` (placeholder message, status `error`, `:77-96`; called from `app/api/main.py:380-387`).
5. **Insert:** `SqlServerConversationRepository.add` (`app/repositories/sqlserver_conversation_repository.py:57-69`) runs `INSERT_TURN_SQL` (`:36-48`) in its own transaction. Columns written: `conversation_id, client_id, user_id, user_full_name, user_message, assistant_response, route, status, created_at, latency_ms, input_tokens, output_tokens, total_tokens, cost_usd, models_used, llm_calls, pricing_version`. (`turn_id` is an IDENTITY.)
6. **DB login:** INSERT-only login (example `infinity_audit_writer`, `database/migration/3_conversation_log.sql:39-48`), configured via `SQL_AUDIT_USER` / `SQL_AUDIT_PASSWORD`.
7. **If the table or migration is missing:** the INSERT fails with a `SQLAlchemyError` → `ConversationLogWriteError` (`sqlserver_conversation_repository.py:66-69`) → logged as `"Conversation turn not persisted"` (`persist_conversation_node.py:113-114`) or `"Direct turn not persisted"` (`direct_turn_log_service.py:134-135`). The user still gets their answer. This is also what happens if migration 4 (`client_id` column) has not been applied. The table must be created by running the migrations; the app never creates it.

### 3.9 Conversation history read path
1. Endpoints: `GET /api/conversations` (`app/api/main.py:278-297`) and `GET /api/conversations/{conversation_id}` (`:300-314`). Both require an authenticated user; `_owner_of(user)` (`:219-221`) builds `ConversationOwner(client_id, user_id)` from the **verified token**, never from the request body.
2. Service: `ConversationHistoryService` (`app/services/conversation_history_service.py:45-91`), page size default 20, max 50 (`:37-38`).
3. **Pagination cursor:** `list_conversations` (`conversation_history_service.py:55-76`) clamps the size, asks the repository for `page_size + 1` rows, returns the first `page_size` and sets `next_before = last item's last_activity_at` if an extra row existed. The client sends it back as `before`; naive values are treated as UTC (`app/api/main.py:287-288`). The repository turns it into `HAVING MAX(created_at) < :before` (`sqlserver_conversation_history_repository.py:70,107-110`).
4. **Owner scoping:** every SQL statement filters `client_id = :client_id AND user_id = :user_id` – in the group query, in the `CROSS APPLY` and in the turns query (`sqlserver_conversation_history_repository.py:56,64,76`). Quick-question rows are excluded from the list with `route NOT LIKE 'quick_question:%'` (`:57,105`).
5. **Opening one chat:** `get_conversation` validates and normalises the UUID (`conversation_history_service.py:87`), reads turns (oldest first), and raises `ConversationNotFoundError` if empty → HTTP 404 (`app/api/main.py:307-309`). "Missing" and "someone else's" look identical, so existence is not leaked.
6. **DB login:** the read repository uses the normal read engine `DatabaseService().engine` (`app/repositories/factory.py:59`), i.e. `SQL_USER`/`SQL_PASSWORD` or Windows auth (`app/services/database_service.py:63-64`). That login needs `SELECT` on `dbo.conversation_turns`.
7. **Errors:** any `SQLAlchemyError` → `ConversationHistoryReadError` → HTTP 503 "Conversation history is temporarily unavailable" (`app/api/main.py:293-296,310-313`). Missing migration 4 produces exactly this.

### 3.10 Metrics collector
`MetricsCollector` (`app/metrics/collector.py:32-127`) keeps counters, gauges and timing lists in plain dicts. `getSummary()` (`:64-71`) returns a `TelemetrySummary` with CPU/RAM from `psutil`, `cache_hit_rate`, `error_rate`, and per-timing min/max/avg/P95. It is **not connected to the API, the graph or any endpoint**; only `tests/test_metrics.py` uses it. Health/readiness and request tracing are handled elsewhere (outside this part).

## 4. Gotchas, known limitations, TODOs

No `TODO`/`FIXME`/`XXX`/`HACK` markers exist in any file of this scope (checked with grep). The items below come from reading the code.

1. **Presenter settings are dead configuration.** `PRESENTER_LLM_*` (`app/config.py:97-100`) are not read anywhere. Changing them has no effect. The `presenter_callback` support in `app/llm/service.py:179-206` is also unused by current callers.
2. **Classifier has no failover and no circuit breaker.** `intent_classifier_node.py:84-93` calls the factory directly. If the classifier provider is down, every question silently falls back to `balance_executor` (`:127-133`, `:166-172`).
3. **Circuit breaker state is per process and unlocked** (`app/llm/service.py:55-57`). With several uvicorn workers each worker has its own counter. The sync `invoke` has no `asyncio.wait_for`; it depends on the HTTP client timeout set at creation.
4. **Report timeout only affects the primary.** `REPORT_LLM_TIMEOUT` is passed as `primary_timeout` (`report_orchestrator_node.py:80`); the secondary still uses `SECONDARY_LLM_TIMEOUT`. Because clients are cached by all arguments including timeout (`factory.py:29`), the report path gets its own cached primary client.
5. **`groq` and `gemini` ignore `*_ENDPOINT`; `openrouter` ignores it too** (fixed URL `factory.py:112`). `self_hosted` silently defaults to `http://localhost:8000/v1` and a dummy key if not configured (`factory.py:90-91,100`) – a misconfiguration will look like a connection error, not a config error.
6. **Factory cache size is 20** (`factory.py:29`). Many distinct (model, key, timeout, streaming) combinations evict older clients; harmless but worth knowing.
7. **Memory is fail-open to "no memory".** If Redis is down, the turn runs without history and nothing is saved (`redis_memory.py:94-98,133-136`); only an error log shows it. The TTL is reset on every save, so an active conversation never expires.
8. **Memory window counts human messages, not tokens.** Very long assistant answers are kept in full; the agent layer's `MAX_PROMPT_CHARS` only shortens `ToolMessage`s (`app/agent/utils.py:34-52`), not AI or human text.
9. **Redis TLS is only a warning** (`redis_client.py:53-54`), and the password check is skipped when `APP_ENV=development` (`:46-47`). Make sure production sets `APP_ENV` correctly. `get_redis_client` is cached, so URL changes need a restart.
10. **`DatabaseLogger` is not usable on SQL Server** (`app/logger/db.py:49-69`): SQLite syntax (`AUTOINCREMENT`, `CREATE TABLE IF NOT EXISTS`), runs DDL on every call, no commit, writes the numeric level and the raw metadata object. `FileLogger`/`JSONLogger` are also unused. `ConsoleLogger` is fixed at DEBUG level (`console.py:62`), so debug lines are always printed.
11. **Metadata is logged as given.** Loggers do not redact by themselves; callers must use `redaction.py`. Some error messages include user ids (e.g. `sqlserver_conversation_repository.py:68`, `sqlserver_conversation_history_repository.py:118,152`) and provider error text (`str(primary_err)` in `service.py`).
12. **`MetricsCollector`, `TokenBudgetService` and `TokenUsageRecord` are not used in production.** Don't assume there is token budgeting or a metrics endpoint. `get_langsmith_metadata` mutates running totals (`token_budget.py:94`). `getSummary` uses camelCase (kept to match the UML).
13. **Pricing file is a test value.** `config/model_pricing.json` contains only `gpt-4o-mini` and its version says "unverified". Any other model (e.g. a Groq or self-hosted model) is stored with cost 0 and `priced=false` in `llm_calls`, and a warning is logged per call. A broken JSON file does not stop the app; it silently zeroes all costs (error log only, `pricing.py:81-86`).
14. **Prefix price matching** (`pricing.py:94-96`): a key such as `gpt-4o` would also price `gpt-4o-mini...` if no more specific key exists. Always add an exact key for each model you use.
15. **Usage depends on the provider reporting `usage_metadata`.** With streaming clients some providers/settings do not report usage; then `usage_reported=false` and 0 tokens are stored (`callback.py:79-83`). Check the `llm_calls` JSON column when costs look like 0.
16. **Migration order matters.** Migration 4 must run before the code that writes `client_id` is deployed. Without it: every INSERT fails (turn logged as not persisted, answer still delivered) and history endpoints return 503. Old rows have `client_id = ''` and are visible only to client-less (demo) sessions until backfilled (`4_conversation_log_client.sql:69-77`).
17. **No GRANT script for the history reader.** Migration 3 only documents `GRANT INSERT` for the audit writer. The read login used by `DatabaseService` needs `SELECT ON dbo.conversation_turns`; that grant is not in the repo. Because the history uses the shared read login, any other code path that runs SQL with that login can technically read every user's conversation rows. Today no such path exists (the language model never writes SQL; every query is a fixed, parameterised query in the data service, and the history queries always filter by client and user), but a dedicated SELECT-only login for history would be stricter.
18. **Repository factory is called twice when logging is disabled.** `app/api/main.py:157` gets `None` and passes it to `build_graph`, which treats `None` as "not injected" and calls `create_conversation_log_repository()` again (`app/agent/graph.py:233-234`). Result is still `None`, but the "disabled" log line appears twice.
19. **`DirectTurnLogService._write` only catches `ConversationLogWriteError`** (`direct_turn_log_service.py:132-135`) although its docstring says it never raises. A non-SQLAlchemy error from a custom repository would propagate. The graph node catches all exceptions (`persist_conversation_node.py:115-116`).
20. **Cursor ties.** The page cursor is `last_activity_at` with a strict `<` (`sqlserver_conversation_history_repository.py:70`). Two conversations whose last turn started in the same millisecond at a page boundary could be skipped. `last_activity_at` is the *start* time of the last turn, not its end.
21. **SQL Server specifics** (`TOP`, `CROSS APPLY`, `UNIQUEIDENTIFIER`, `ISJSON`, `DATETIME2`) are isolated in the two `sqlserver_*` repository files and the migrations. All timestamps are stored as naive UTC.

## 5. "How do I…" recipes

### Switch the primary/secondary LLM provider or model
1. Set in the environment (or `.env`): `PRIMARY_LLM_PROVIDER` (one of `groq|openai|gemini|self_hosted|openrouter`), `PRIMARY_LLM_MODEL`, `PRIMARY_LLM_API_KEY`, and `PRIMARY_LLM_ENDPOINT` (only for `openai`/`self_hosted`). Same for `SECONDARY_LLM_*`; leave `SECONDARY_LLM_PROVIDER` empty to run without fallback (a warning is logged, `service.py:112-117`).
2. For the classifier set `CLASSIFIER_LLM_PROVIDER/MODEL/API_KEY`.
3. Restart the process (settings and clients are cached: `app/config.py` `get_settings` is `lru_cache`d; `factory.py:29`).
4. Add a price for the new model (next recipe), otherwise its cost is recorded as 0.
5. Make sure the provider's LangChain package is installed (`langchain_groq`, `langchain_openai`, `langchain_google_genai`).

### Add a new LLM provider
1. In `app/llm/factory.py`, add an `elif provider == "<name>":` branch inside `_get_cached_client` (before the `else` at line 120) that lazily imports the LangChain class and returns it with `**common_kwargs`.
2. Update the provider list in the docstrings (`factory.py:3-6`, `factory.py:141`, `app/llm/__init__.py:3-4`).
3. Nothing else changes: `LLMService` and the classifier only call `LLMFactory.create_client`.
4. Check that the new provider returns `usage_metadata` and a `model_name`/`model` in `response_metadata`, or cost tracking will record zeros/`unknown` (`app/usage/callback.py:74-107`).
5. Add tests in the style of `tests/test_llm_service.py`.

### Change timeouts, retries or the circuit breaker
Set `PRIMARY_LLM_TIMEOUT`, `SECONDARY_LLM_TIMEOUT`, `REPORT_LLM_TIMEOUT`, `LLM_MAX_RETRIES`, `LLM_CIRCUIT_BREAKER_FAILURES`, `LLM_CIRCUIT_BREAKER_COOLDOWN` (`app/config.py:196-203`). Restart.

### Update model prices
1. Edit `config/model_pricing.json`: add/modify entries under `models` with the **exact model name the provider reports** (look at the `models_used` / `llm_calls` columns of `dbo.conversation_turns` to see it). Units are USD per 1,000,000 tokens.
2. Bump `version` (it is stored on every row as `pricing_version`, so old rows stay explainable).
3. Optionally point `MODEL_PRICING_FILE` to another file (relative to the repo root or absolute).
4. Restart (the table is loaded once when the graph is built, `app/agent/graph.py:235-236`). Watch the logs for "Could not load model pricing" or "No pricing configured for model".

### Change the memory window or TTL
Set `SHORT_TERM_MEMORY_WINDOW` (number of recent user questions kept, default 2) and `SHORT_TERM_MEMORY_TTL_SECONDS` (default 86400) (`app/config.py:266-267`). Restart. Note that executor prompts also keep only `HISTORY_TURNS = 2` (`app/agent/executor_call.py:40`), a code constant; raise both if you want more context to reach the model.

### Replace Redis for short-term memory
1. Write a new class implementing `ShortTermMemory` (`app/memory/base.py:26-51`): `load`, `save`, `clear`. Keep the same rules: reject empty thread ids, prune to the window, drop `ToolMessage`s and tool-calling `AIMessage`s, apply a TTL, never log thread ids in clear.
2. Replace `RedisShortTermMemory()` in `app/agent/nodes/load_memory_node.py:54` and `app/agent/nodes/save_memory_node.py:47` (today they construct the Redis class directly; ideally inject a factory).
3. Keep using `build_thread_id` from `app/memory/thread_key.py`; isolation depends on it.
4. Note Redis is also used by auth (`app/auth/factory`, `app/auth/throttle`) and rate limiting through `get_redis_client`; replacing memory does not remove the Redis dependency.

### Replace SQL Server for the conversation log / history
1. Implement `ConversationLogRepository.add` (`app/repositories/conversation_repository.py:29-38`) and `ConversationHistoryRepository.list_conversations` / `get_turns` (`app/repositories/conversation_history_repository.py:36-63`) for the new store. Raise `ConversationLogWriteError` / `ConversationHistoryReadError` on failure. Filter every read by both `client_id` and `user_id`; exclude `quick_question:%` routes from the list; return aware UTC datetimes; store costs with 8-decimal precision.
2. Create the equivalent of `dbo.conversation_turns` including `client_id` and the two (client_id, user_id, …) indexes (see `3_conversation_log.sql` and `4_conversation_log_client.sql`).
3. Change only `app/repositories/factory.py:44-59` to construct the new classes (with an INSERT-only credential for writing and a SELECT-only one for reading). Nothing in the graph, services or API needs to change.
4. Run `tests/test_conversation_log.py`, `tests/test_conversation_history.py` and `tests/test_conversation_scope.py`.

### Turn the conversation log on/off
On: run migrations 3 and 4, create the INSERT-only login, set `SQL_AUDIT_USER` and `SQL_AUDIT_PASSWORD`, keep `CONVERSATION_LOG_ENABLED=true`, grant the read login `SELECT` on the table for history. Off: `CONVERSATION_LOG_ENABLED=false` (history endpoints still read whatever is in the table).
