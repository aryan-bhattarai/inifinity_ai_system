# Handover Part 1: REST API, authentication, multi-tenancy security, LLM Guard, configuration

> **Part 1 of the INFINITY AI handover.** Start with [HANDOVER.md](HANDOVER.md) for the overview, the feature map
> and the list of risks. Line numbers refer to git commit `9c987d9` (2026-12-08); if the code has changed since,
> search for the function or class name shown next to the line number.

All paths are relative to the repository root. `path:N` is one line, `path:A-B` is a range. Every line number was read from the code as of commit `9c987d9` (main branch).

---

## 1. Plain-language overview

The service is a FastAPI web application (`app/api/main.py`). Bank staff ("users") belong to a bank ("client" / tenant) and have rights to some or all of that bank's branches.

1. **Login.** The frontend sends client id, username, password and (optionally) one branch to `POST /api/auth/login`. The server reads the user from a separate **control database** (tables `control.client`, `control.app_user`, `control.user_branch_right`) using a read-only SQL login, checks the scrypt password hash, and works out which branches the session may see. Repeated wrong passwords lock that client+username for a while (Redis counter).
2. **Tokens.** On success it returns two tokens:
   - a short-lived **access token** (a signed JWT, 15 minutes by default) that carries the client id, user id, scope (`ALL` or `BRANCHES`), branch list and a login-session id (`sid`);
   - a long-lived opaque **refresh token** (random string). Only its SHA-256 hash is stored in Redis. It is single-use: `POST /api/auth/refresh` swaps it for a new pair. Re-using an old one is treated as theft and kills the whole session.
3. **Every other request** sends `Authorization: Bearer <access token>`. `get_current_user` (`app/api/auth.py`) verifies the JWT (no database call), checks in Redis that the session was not logged out or revoked, and builds a `UserContext`. The client and branches used everywhere downstream come ONLY from the verified token; the request body can never choose them.
4. **Chat.** `POST /api/chat/stream` runs the LangGraph agent and streams Server-Sent Events. The user's text is scanned by a remote **LLM Guard** server over gRPC/TLS before any LLM sees it, and the final answer is scanned again before it is sent. If the Guard is unreachable the request is refused (fail closed) unless `LLM_GUARD_FAIL_OPEN=true` (dev only).
5. **Quick questions** (`/api/chat/quick*`) are four fixed "bubble" questions answered by pre-written SQL files, with no LLM.
6. **History** (`/api/conversations*`) returns only the caller's own past chats (filtered by client AND user).
7. **Cross-cutting:** a per-user Redis rate limit on the expensive routes, a request-id / security-headers middleware, `/healthz` and `/readyz` probes, CORS restricted to configured origins, interactive docs off outside development, and a production start-up check that refuses to start with unsafe settings.

Fail-open vs fail-closed summary (important for operations):

| Component | Redis / dependency down | Where |
|---|---|---|
| Refresh-token store and per-request revocation check | **Fail closed** (503) | `app/auth/refresh_store.py:199-205`, `app/api/auth.py:70-76` |
| Control DB (login, refresh) | **Fail closed** (503) | `app/auth/sqlserver_directory.py:61-62,83-84`, `app/api/main.py:186-188` |
| Branch catalog (DIM_BRANCH lookup at login) | **Fail closed** (503) | `app/auth/branch_catalog.py:60-61` |
| LLM Guard input/output scan | **Fail closed** unless `LLM_GUARD_FAIL_OPEN=true` | `app/security/pipeline.py:59-72`, `app/validator/llm_output_validator.py:70-83` |
| Login throttle (brute-force lockout) | **Fail open** (attempts allowed, error logged) | `app/auth/throttle.py:89-91,100-101,107-108` |
| Per-user rate limiter | **Fail open** (request allowed, error logged) | `app/api/rate_limit.py:89-91` |

---

## 2. Endpoint reference

All routes are defined in `app/api/main.py` except the health routes (`app/api/health.py`, included at `app/api/main.py:153`). There is no URL prefix/version other than what is shown.

| Method | Path | Handler | Auth | Rate limited | Request model | Response model | Status codes |
|---|---|---|---|---|---|---|---|
| GET | `/healthz` | `liveness` `app/api/health.py:125-128` | No | No | – | `{"status":"ok"}` | 200 |
| GET | `/readyz` | `readiness` `app/api/health.py:131-142` | No | No | – | JSON `{status, checks, llm_guard, chat_available}` | 200 ready, 503 not ready |
| POST | `/api/auth/login` | `login` `app/api/main.py:164-189` | No (this IS login) | No (but login throttle) | `LoginRequest` `app/api/models.py:40-49` | `TokenResponse` `app/api/models.py:60-72` | 200; 401 invalid credentials (+`WWW-Authenticate: Bearer`); 403 branch not permitted / too many branches; 422 body shape; 429 locked (+`Retry-After`); 503 control DB or Redis down |
| POST | `/api/auth/refresh` | `refresh_session` `app/api/main.py:192-207` | No (uses refresh token) | No | `RefreshRequest` `app/api/models.py:52-57` | `TokenResponse` | 200; 401 "Session expired"; 422; 503 |
| POST | `/api/auth/logout` | `logout` `app/api/main.py:210-216` | No (uses refresh token) | No | `RefreshRequest` | empty | 204 (also for unknown tokens); 422; 503 Redis down |
| GET | `/api/chat/quick-questions` | `get_quick_questions` `app/api/main.py:240-243` | Yes (`get_current_user`) | No | – | list of `{id, question}` (no model) | 200; 401; 403; 503 |
| POST | `/api/chat/quick` | `quick_chat` `app/api/main.py:246-275` | Yes (`enforce_rate_limit` → `get_current_user`) | **Yes** | `QuickQuestionRequest` `app/api/models.py:98-101` | `{"response": "<markdown>"}` (no model) | 200; 401; 403; 404 unknown question id; 422; 429; 500 any other failure (re-raised, `app/api/main.py:271-273`) |
| GET | `/api/conversations` | `list_conversations` `app/api/main.py:278-297` | Yes | No | query `limit` (1..`MAX_PAGE_SIZE`, default `DEFAULT_PAGE_SIZE`, from `app/services/conversation_history_service.py`), `before` (datetime cursor; naive treated as UTC, `app/api/main.py:287-288`) | `ConversationListResponse` `app/api/models.py:114-135` | 200; 401; 403; 422; 503 history store down |
| GET | `/api/conversations/{conversation_id}` | `get_conversation` `app/api/main.py:300-314` | Yes | No | path `conversation_id: UUID` | `ConversationResponse` `app/api/models.py:148-171` | 200; 401; 403; 404 missing OR someone else's (same answer on purpose, `app/api/main.py:307-309`); 422 not a UUID; 503 |
| POST | `/api/chat/stream` | `chat_stream` `app/api/main.py:317-392` | Yes (`enforce_rate_limit`) | **Yes** | `ChatRequest` `app/api/models.py:75-95` | `text/event-stream` (SSE) | 200 stream; 401; 403; 422 empty/too long message; 429; errors after the stream started arrive as an `error` event |
| GET | `/docs`, `/redoc`, `/openapi.json` | FastAPI built-ins, toggled at `app/api/main.py:130-141` | No | No | – | – | Only exist when docs are enabled (see 4.15) |

Common auth errors from `get_current_user` (`app/api/auth.py:53-90`): 401 "Authentication required" (no header), 401 "Could not validate credentials" (bad/expired token or revoked session), 503 "Authentication service unavailable" (Redis down), 403 "Forbidden" (`X-Client-Id` header disagrees with token).

`/api/chat/quick` and `/api/chat/stream` share ONE rate-limit counter per user (key `rate:<client>:<user>`).

### SSE event stream of `POST /api/chat/stream`

Built by `event_generator` at `app/api/main.py:326-390`, returned as `EventSourceResponse` at `app/api/main.py:392`. The graph is run with `stream_mode="updates"` (`app/api/main.py:343-345`), so the server sees one state delta per graph node, not individual LLM tokens.

| Event | When | `data` (JSON) | Code |
|---|---|---|---|
| `tool_start` | Node `tool_execution_node` produced a `ToolMessage` (one event per tool message) | `{"tool": "<tool name or 'database_query'>"}` | `app/api/main.py:351-358` |
| `chart` | A user-visible node's `final_output` starts with `CHART_SVG:` | `{"svg": "<svg…>", "title": "Generated Chart"}` | `app/api/main.py:366-371` |
| `token` | A user-visible node's `final_output` is non-empty text | `{"text": "<the whole markdown answer>"}` | `app/api/main.py:372-373` |
| `error` | Any exception while running the graph. The failed turn is written to the turn log first. Text is always the fixed `GENERIC_STREAM_ERROR` (`app/api/main.py:111`), never exception text | `{"detail": "The request could not be completed."}` | `app/api/main.py:375-388` |
| `done` | Always last, also after `error` | `{"conversation_id": "<uuid>"}` (new uuid when the request had none, `app/api/main.py:323`) | `app/api/main.py:390` |

Only the nodes in `USER_VISIBLE_NODES` (`app/api/main.py:114-116`: `output_sanitization_node`, `graceful_fallback_node`, `security_fallback_node`) may emit text. So text reaches the user only after the output Guard passed it, or as a fixed fallback text. In practice the whole answer arrives as ONE `token` event (not word by word, despite wording in `data/api_endpoints.md:30`). `API_DOCS.md` does not list the `error` event.

---

## 3. File-by-file reference

### `app/api/__init__.py` (13 lines)
**Purpose:** Package docstring only; lists the API modules and states that the API never lets a caller choose its own client or branch scope.

| Lines | Name | What it does |
|---|---|---|
| 1-13 | module docstring | Describes `main`, `auth`, `models`, `quick_questions_handler`. (It omits `health`, `middleware`, `rate_limit`.) |

**Used by:** nothing imports names from it. **Depends on:** nothing.

### `app/api/main.py` (404 lines)
**Purpose:** Builds the FastAPI app at import time, installs CORS and request-context middleware, runs fail-fast configuration checks, wires the history/turn-log services and the LangGraph graph, and defines the auth, quick-question, history and chat-stream routes.

| Lines | Name | What it does |
|---|---|---|
| 1-47 | module docstring | Route list and design notes. |
| 108 | `logger` | `ConsoleLogger(name="API")`. |
| 109 | `DEVELOPMENT_ENV` | `"development"`. |
| 110 | `ANY_ORIGIN` | `"*"`. |
| 111 | `GENERIC_STREAM_ERROR` | Fixed error text sent in the SSE `error` event. |
| 112 | `TOOL_NODE` | `"tool_execution_node"`, the node that triggers `tool_start`. |
| 114-116 | `USER_VISIBLE_NODES` | Only these nodes' `final_output` is streamed. |
| 119-125 | `allowed_cors_origins()` | Splits `CORS_ALLOWED_ORIGINS`; if empty and `APP_ENV=development` returns `["*"]`, otherwise the list (possibly empty = no browser origin allowed). |
| 128 | `settings` | Cached settings. |
| 129 | `enforce_production_settings(settings)` | Refuses to start in production with unsafe settings (see 4.14). |
| 130-134 | `_docs_enabled` | `ENABLE_API_DOCS` if set, else on only in development. |
| 136-141 | `app = FastAPI(...)` | Title "COPOMIS AI Backend"; `/docs`, `/redoc`, `/openapi.json` set to `None` when docs are off. |
| 144-150 | CORS middleware | `allow_credentials=False`, all methods and headers. |
| 152 | `RequestContextMiddleware` | Installed with `hsts=True` only when `APP_ENV=production`. Added last, so it is the outermost middleware. |
| 153 | `include_router(health_router)` | Adds `/healthz`, `/readyz`. |
| 155 | `get_token_service()` | Fail fast if JWT settings are unsafe (`AuthConfigurationError`). |
| 156 | `validate_redis_settings(settings)` | Outside development `REDIS_URL` must contain a password (`app/memory/redis_client.py:44-54`). |
| 157-160 | repositories, services, `graph` | Turn-log repository, `DirectTurnLogService`, `ConversationHistoryService`, LangGraph graph. |
| 161 | `QUICK_QUESTION_TEXT_BY_ID` | id → question text, for the turn log. |
| 164-189 | `login` | Calls `AuthService.login` in a threadpool; maps errors: `InvalidCredentialsError`→401, `TooManyAttemptsError`→429 + `Retry-After`, `BranchNotPermittedError`/`TooManyBranchesError`→403 (detail = the error text), `DirectoryUnavailableError`/`SessionStoreUnavailableError`→503. |
| 192-207 | `refresh_session` | `AuthService.refresh`; `InvalidRefreshTokenError`→401 "Session expired"; store errors→503. |
| 210-216 | `logout` | `AuthService.logout`; 204; Redis down→503. |
| 219-221 | `_owner_of(user)` | `ConversationOwner(client_id, user_id)` from the verified token. |
| 224-237 | `_token_response(result)` | Builds `TokenResponse` from `LoginResult` (`token_type="bearer"`). |
| 240-243 | `get_quick_questions` | Returns the four `{id, question}` entries. |
| 246-275 | `quick_chat` | Runs `execute_quick_question` in a threadpool; logs every outcome to the turn log (`log_turn`, 252-263); `ValueError`→404; other errors logged as ERROR turn and re-raised (500). |
| 278-297 | `list_conversations` | Paged history of the caller; `ConversationHistoryReadError`→503. |
| 300-314 | `get_conversation` | All turns of one conversation; not-found and not-yours both 404. |
| 317-392 | `chat_stream` | Builds the per-turn config from the token's user (330-338, via `build_turn_config`), streams graph updates as SSE (see section 2). |
| 395-404 | `__main__` block | `uvicorn.run("app.api.main:app")` on `API_HOST`/`API_PORT`; auto-reload only in development. |

**Used by:** uvicorn (`scripts/run_api.sh`, `scripts/launch_main.sh`, `python -m app.api.main`); tests `tests/test_auth_api.py`, `tests/test_conversation_history.py`.
**Depends on:** `app.agent.*` (graph, turn config, `TURN_STARTED_AT_KEY`), `app.api.auth/health/middleware/models/quick_questions_handler/rate_limit`, `app.auth.errors/factory/login_service`, `app.config`, `app.memory.redis_client`, `app.models.*`, `app.repositories.*`, `app.services.*`, `app.startup_checks`, `app.usage.callback`, `fastapi`, `sse_starlette`, `langchain_core`.

### `app/api/auth.py` (90 lines)
**Purpose:** The FastAPI dependency `get_current_user` that turns a bearer access token into a `UserContext`, after checking the JWT and the session revocation marker, and enforcing that an optional `X-Client-Id` header matches the token.

| Lines | Name | What it does |
|---|---|---|
| 40 | `CLIENT_ID_HEADER` | `"X-Client-Id"`. |
| 41 | `BEARER_CHALLENGE` | `{"WWW-Authenticate": "Bearer"}` header for 401s. |
| 43 | `logger` | `ConsoleLogger(name="API_Auth")`. |
| 44 | `bearer_scheme` | `HTTPBearer(auto_error=False)` so this module produces its own 401. |
| 47-50 | `_unauthorized(detail)` | Builds a 401 `HTTPException` with the challenge header. |
| 53-90 | `get_current_user(...)` | 64-65 no credentials→401; 66-69 `TokenService.verify` fails→401; 70-76 `is_revoked(sid)` Redis error→503; 77-78 revoked→401; 80-89 header client ≠ token client (case-insensitive)→log warning + 403; 90 returns `principal.to_user_context()`. |

**Used by:** `app/api/main.py` (quick-questions, conversations), `app/api/rate_limit.py:106-119` (wraps it), tests.
**Depends on:** `app.auth.errors`, `app.auth.factory` (`get_session_store`, `get_token_service`), `app.auth.refresh_store`, `app.auth.token_service`, `app.logger.console`, `app.services.user_service.UserContext`.

### `app/api/health.py` (142 lines)
**Purpose:** Liveness (`/healthz`) and readiness (`/readyz`) endpoints. Readiness probes Redis, the control DB and the data DB in parallel and reports the LLM Guard separately.

| Lines | Name | What it does |
|---|---|---|
| 45 | `GUARD_PROBE_TIMEOUT_SECONDS` | 1.5 s to wait for the gRPC channel. |
| 46-47 | `OK`, `UNAVAILABLE` | Result words (no error text is ever returned). |
| 49-50 | `logger`, `router` | `APIRouter(tags=["health"])`. |
| 53-86 | `ReadinessProbes` | Holds `required` probes, `guard` probe and `guard_required`. `run()` (66-86) runs required probes in a `ThreadPoolExecutor`, logs failures, returns `({name: ok/unavailable}, all_ok)`. |
| 89-90 | `_probe_redis` | `get_redis_client().ping()`. |
| 93-95 | `_probe_data_database` | `SELECT 1` on the data engine (`DatabaseService().engine`, a process-wide engine). |
| 98-108 | `_probe_guard` | `grpc.channel_ready_future(AnalyticsGuardClient().channel).result(timeout=1.5)`; True/False. |
| 111-122 | `get_readiness_probes` | Cached; required = `redis`, `control_db` (`get_user_directory().ping()`), `data_db`; `guard_required = not LLM_GUARD_FAIL_OPEN`. |
| 125-128 | `liveness` | `GET /healthz` → `{"status": "ok"}`. |
| 131-142 | `readiness` | `GET /readyz` → `status` ready/not_ready, `checks`, `llm_guard` up/down, `chat_available = ready and (guard_up or not guard_required)`; HTTP 200 if ready else 503. The Guard being down does NOT make the instance "not ready". |

**Used by:** `app/api/main.py:153`, `scripts/launch_main.sh` (waits for `/readyz`), `tests/test_middleware_and_health.py`.
**Depends on:** `app.auth.factory.get_user_directory`, `app.config`, `app.memory.redis_client`, `app.security.guard_client` (lazy import at 100), `app.services.database_service`, `grpc`, `sqlalchemy`.

### `app/api/middleware.py` (108 lines)
**Purpose:** Pure-ASGI `RequestContextMiddleware`: request id, security response headers, `no-store` on auth routes, optional HSTS and one access-log line per request. Pure ASGI so it never buffers the SSE stream.

| Lines | Name | What it does |
|---|---|---|
| 37 | `REQUEST_ID_HEADER` | `"X-Request-ID"`. |
| 38 | `HSTS_VALUE` | `max-age=31536000; includeSubDomains`. |
| 39 | `NO_STORE_PATH_PREFIX` | `/api/auth`. |
| 40 | `MILLISECONDS_PER_SECOND` | 1000. |
| 41 | `_VALID_REQUEST_ID` | `^[A-Za-z0-9._-]{8,64}$` (stops log injection). |
| 42-46 | `_SECURITY_HEADERS` | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`. |
| 48 | `logger` | `ConsoleLogger(name="ACCESS")`. |
| 51-108 | `RequestContextMiddleware` | `__init__` 54-56 (`hsts` flag); `__call__` 58-98: non-HTTP scopes pass through (60-62), sets `scope["state"]["request_id"]` (64-65), wraps `send` (69-82) to add headers on `http.response.start`, logs method/path/status/duration/client IP in `finally` (86-98); `_request_id` 100-108 reuses a valid incoming id or makes `uuid4().hex`. |

**Used by:** `app/api/main.py:152`, `tests/test_middleware_and_health.py`. **Depends on:** `app.logger.console`, `starlette`.

### `app/api/models.py` (171 lines)
**Purpose:** Pydantic request/response bodies. Requests bound size and shape before any service runs; secrets use `SecretStr`.

| Lines | Name | What it does |
|---|---|---|
| 30 | `CLIENT_ID_PATTERN` | `^[A-Za-z0-9._-]+$`. |
| 31 | `BRANCH_ID_PATTERN` | `^[A-Za-z0-9]+$`. |
| 32-37 | length limits | client id 64, username 100, password 256, branch 10, refresh token 20..512. |
| 40-49 | `LoginRequest` | `client_id`, `username`, `password: SecretStr`, optional `branch_id`. |
| 52-57 | `RefreshRequest` | `refresh_token: SecretStr` (used by refresh AND logout). |
| 60-72 | `TokenResponse` | `access_token`, `token_type`, `expires_in`, `refresh_token`, `refresh_expires_in`, `client_id`, `user_id`, `full_name`, `scope` (`ALL`/`BRANCHES`), `allowed_branches` (empty for ALL). |
| 75-95 | `ChatRequest` | `message`, optional `conversation_id: UUID`. Validator `_bounded_message` (85-95) trims, rejects empty, rejects longer than `MAX_CHAT_MESSAGE_CHARS` → 422. |
| 98-101 | `QuickQuestionRequest` | `question_id: str` (no pattern; unknown ids give 404 later). |
| 104-111 | `ConversationSummaryResponse` | One row of the list. |
| 114-135 | `ConversationListResponse` | `items`, `next_before`; `from_page` 120-135. |
| 138-145 | `ConversationTurnResponse` | `turn_id`, `user_message`, `assistant_response`, `status`, `created_at`. |
| 148-171 | `ConversationResponse` | `conversation_id`, `turns`; `from_turns` 154-171. |

**Used by:** `app/api/main.py`. **Depends on:** `app.config`, `app.models.conversation_history`, `pydantic`.

### `app/api/quick_questions_handler.py` (171 lines)
**Purpose:** The four fixed "bubble" questions and their execution: picks a `.sql` file from `database/quick-questions-answers/` by id, runs it on the client's data source with bound branch codes and date, and formats markdown. No LLM, no Guard.

| Lines | Name | What it does |
|---|---|---|
| 37-54 | `QUICK_QUESTIONS` | q1 total deposit, q2 total loans, q3 CD ratio, q4 compare deposits of branch 001 vs 002. |
| 56 | `QUICK_QUESTION_IDS` | Frozenset of ids. |
| 57 | `COMPARED_BRANCHES` | `("001", "002")`. |
| 58 | `NO_DATA_TEXT` | `"No data is available"`. |
| 59 | `ISO_DATE_LENGTH` | 10. |
| 60 | `_ACTIVE_BRANCHES_SQL` | `SELECT branch_code FROM DIM_BRANCH WHERE is_active = 1`. |
| 61-63 | `_LATEST_DATE_SQL` | `MAX(date_ad)` from `vw_MetricSnapshot` for the branch list (expanding bind). |
| 64-68 | `_SQL_DIR` | `<repo>/database/quick-questions-answers`. |
| 71-77 | `_read_sql(filename)` | Reads the file; if it contains `:branch_codes`, binds it as expanding. File is re-read on every call. |
| 80-84 | `_branch_codes(conn, user)` | Branch users: their token list; all-branch users: every active branch in `DIM_BRANCH`. |
| 87-90 | `_latest_date` | Latest date with data, or None. |
| 93-96 | `_no_data` | "No data is available on <date>." answer. |
| 99-171 | `execute_quick_question(question_id, user, date_ad=None)` | 104-105 unknown id → `ValueError` (404); 107-110 `get_data_source_resolver().for_client(client_id)`, unknown client → "Access Denied" text; 118-127 q1 (`q1_total_deposits.sql`); 129-138 q2 (`q2_total_loans.sql`); 140-149 q3 (`q3_cd_ratio.sql`); 151-153 q4 requires access to BOTH 001 and 002; 155-171 q4 runs `q4_branch_comparison.sql` with only `date_ad`. |

**Used by:** `app/api/main.py:74,243,267`; `tests/test_quick_questions.py`. **Depends on:** `app.services.user_service.UserContext`, `app.tenancy.data_source`, `sqlalchemy`.

### `app/api/rate_limit.py` (119 lines)
**Purpose:** Per-user fixed-window rate limit stored in Redis (shared by all workers) and the FastAPI dependency `enforce_rate_limit` used by the chat routes.

| Lines | Name | What it does |
|---|---|---|
| 43 | `KEY_PREFIX` | `"rate"` → keys `rate:<client>:<user>`. |
| 44 | `WINDOW_SECONDS` | second=1, minute=60, hour=3600. |
| 45 | `_RULE_PATTERN` | `<count>/<second|minute|hour>`. |
| 48-53 | `RateRule` | `limit`, `window_seconds`. |
| 56-61 | `RateDecision` | `allowed`, `retry_after_seconds`. |
| 64-69 | `parse_rate_limit(text)` | Parses the setting; `ValueError` on bad text or count < 1. |
| 72-94 | `RedisRateLimiter` | `check(identity)` 80-94: one MULTI transaction `SET key 0 EX window NX` + `INCR` + `TTL`; over limit → `allowed=False`, `retry_after=max(ttl,1)`; `RedisError` → allowed (fail open) + error log. |
| 97-103 | `get_rate_limiter()` | Cached; `None` when `RATE_LIMIT_ENABLED=false`. |
| 106-119 | `enforce_rate_limit(user, limiter)` | Depends on `get_current_user`; raises 429 with `Retry-After`; returns the `UserContext`. |

**Used by:** `app/api/main.py:247,318`; `app/startup_checks.py:25,70`; `tests/test_rate_limit.py`. **Depends on:** `app.api.auth`, `app.config`, `app.logger`, `app.memory.redis_client`, `app.services.user_service`, `redis`.

### `app/auth/__init__.py` (20 lines)
**Purpose:** Docstring listing the auth modules. Exports nothing. Key note at line 19: after login the client id comes only from the signed token.

### `app/auth/branch_catalog.py` (62 lines)
**Purpose:** Interface + SQL Server implementation answering "is this branch code an open branch of this client?", used before narrowing a session to one branch.

| Lines | Name | What it does |
|---|---|---|
| 32-34 | `_OPEN_BRANCH_SQL` | `SELECT 1 FROM DIM_BRANCH WHERE branch_code = :branch_code AND is_active = 1`. |
| 37-46 | `BranchCatalog` (Protocol) | `is_open_branch(client_id, branch_code) -> bool`. |
| 49-62 | `SqlServerBranchCatalog` | Runs the query on the data engine; `SQLAlchemyError` → `DirectoryUnavailableError` (503). Note: `client_id` is not used in the query because all served clients share one data DB (docstring 18-21). |

**Used by:** `app/auth/scope.py`, `app/auth/factory.py:112-115`, `tests/auth_support.py`. **Depends on:** `app.auth.errors`, `sqlalchemy`.

### `app/auth/directory.py` (71 lines)
**Purpose:** The read-only `UserDirectory` interface to the control database and its frozen record types. Keeps login logic independent of SQL Server.

| Lines | Name | What it does |
|---|---|---|
| 24-29 | `ClientRecord` | `client_id`, `is_active`. |
| 32-43 | `UserRecord` | `client_id`, `user_id`, `username`, `full_name`, `password_hash`, `is_active`, `all_branches`, `branch_codes`. |
| 46-71 | `UserDirectory` (Protocol) | `find_client` 49-55, `find_user(client_id, username)` 57-63, `ping` 65-71; all may raise `DirectoryUnavailableError`. |

**Used by:** `sqlserver_directory`, `login_service`, `refresh_service`, `scope`, `factory`, tests. **Depends on:** stdlib only.

### `app/auth/errors.py` (70 lines)
**Purpose:** Auth exception hierarchy; each maps to one HTTP status in the API.

| Lines | Name | HTTP mapping |
|---|---|---|
| 25-26 | `AuthError` | base class |
| 29-30 | `InvalidCredentialsError` | 401 (unknown client, unknown user, wrong password, inactive: never distinguished) |
| 33-38 | `TooManyAttemptsError(retry_after_seconds)` | 429 + `Retry-After` |
| 41-42 | `BranchNotPermittedError` | 403 at login; 401 at refresh (wrapped) |
| 45-46 | `TooManyBranchesError` | 403 at login; 401 at refresh |
| 49-50 | `DirectoryUnavailableError` | 503 |
| 53-54 | `InvalidRefreshTokenError` | 401 |
| 57-58 | `SessionStoreUnavailableError` | 503 |
| 61-62 | `InvalidTokenError` | 401 |
| 65-66 | `TenantMismatchError` | defined but never raised (`app/api/auth.py` returns 403 directly) |
| 69-70 | `AuthConfigurationError` (not an `AuthError`) | stops startup |

**Used by:** `app/api/main.py`, `app/api/auth.py`, all `app/auth/*`, tests. **Depends on:** nothing.

### `app/auth/factory.py` (147 lines)
**Purpose:** Composition root of auth: builds the control-DB engine, the directory, and cached (`lru_cache`) token service, branch catalog, session store and `AuthService` from settings.

| Lines | Name | What it does |
|---|---|---|
| 56 | `logger` | `ConsoleLogger(name="Auth_Factory")`. |
| 59-75 | `create_control_engine(settings)` | Returns `None` unless `CONTROL_SQL_DB`, `CONTROL_SQL_USER`, `CONTROL_SQL_PASSWORD` are all set; server = `CONTROL_SQL_SERVER` or `SQL_SERVER`; SQL auth only (`UID/PWD`); `pool_pre_ping=True`, login timeout `DB_CONNECT_TIMEOUT_SECONDS`. Never falls back to the data DB identity. |
| 78-87 | `create_user_directory(settings)` | `SqlServerUserDirectory`, or `UnconfiguredUserDirectory` + warning when no engine. |
| 90-93 | `get_token_service()` | Cached `TokenService(build_token_settings(settings))`. |
| 96-103 | `validate_session_settings(settings)` | Refresh TTL and session max must be > 0 and max ≥ TTL, else `AuthConfigurationError`. |
| 106-109 | `get_user_directory()` | Cached directory (one engine/pool). |
| 112-115 | `get_branch_catalog()` | Cached `SqlServerBranchCatalog(DatabaseService().engine)`. |
| 118-121 | `get_session_store()` | Cached `RedisRefreshTokenStore(redis, REFRESH_SESSION_MAX_SECONDS)`. |
| 124-147 | `get_auth_service()` | Cached; validates session settings, wires directory, catalog, `ScryptPasswordHasher`, token service, `RedisLoginThrottle`, `RefreshService`. Built lazily on first login/refresh, so bad session settings surface then (not at startup). |

**Used by:** `app/api/main.py:85,155,165,193,211`, `app/api/auth.py:34`, `app/api/health.py:39,117`, tests. **Depends on:** all `app.auth.*`, `app.config`, `app.logger.console`, `app.memory.redis_client`, `app.services.database_service`, `sqlalchemy`.

### `app/auth/login_service.py` (171 lines)
**Purpose:** `AuthService`, the entry point for login, refresh and logout. Handles input shape check, throttle, timing-safe authentication, scope resolution, session start and access-token issue.

| Lines | Name | What it does |
|---|---|---|
| 51 | `_CLIENT_ID_PATTERN` | `^[A-Za-z0-9._-]{1,64}$`. |
| 52 | `_TIMING_DECOY_PASSWORD` | Plain string hashed once at startup to make a decoy hash (not a secret). |
| 55-61 | `LoginResult` | `principal`, `token` (`IssuedToken`), `refresh` (`IssuedRefreshToken`). |
| 64-171 | `AuthService` | |
| 71-88 | `__init__` | Injected directory, branches, hasher, tokens, throttle, sessions, logger; computes `_decoy_hash` (88). |
| 90-140 | `login(client_id, username, password, branch_id)` | See walk-through 4.1. |
| 142-147 | `refresh(refresh_token)` | Delegates to `RefreshService.renew`. |
| 149-151 | `logout(refresh_token)` | Delegates to `RefreshService.end`. |
| 153-157 | `_reject_if_locked(key)` | `TooManyAttemptsError` when throttle says wait > 0. |
| 159-171 | `_authenticate(...)` | Looks up client, then user (only if client exists), ALWAYS runs `hasher.verify` (against decoy if no user), returns user only if client active, user active and password ok. |

**Used by:** `app/api/main.py`, `app/auth/factory.py`, tests. **Depends on:** `branch_catalog`, `directory`, `errors`, `models`, `password`, `refresh_service`, `refresh_store.new_session_id`, `scope`, `throttle`, `token_service`, `app.logger`.

### `app/auth/models.py` (51 lines)
**Purpose:** `AccessScope` enum and `Principal` (verified identity inside an access token), with conversion to the `UserContext` the agent/tools use.

| Lines | Name | What it does |
|---|---|---|
| 25-29 | `AccessScope` | `ALL` (every branch of the client) / `BRANCHES` (listed branches). |
| 32-41 | `Principal` | `client_id`, `user_id`, `full_name`, `scope`, `branches` (empty for ALL), `session_id`. |
| 43-51 | `Principal.to_user_context()` | → `UserContext(user_id, full_name, allowed_branches, client_id, all_branches)`. |

**Used by:** `scope`, `token_service`, `login_service`, `refresh_service`, `app/api/auth.py:90`, tests. **Depends on:** `app.services.user_service.UserContext`.

### `app/auth/password.py` (109 lines)
**Purpose:** scrypt password hashing (stdlib `hashlib.scrypt`) with self-describing stored format and constant-time verification.

| Lines | Name | What it does |
|---|---|---|
| 30 | `SCHEME` | `"scrypt"`. |
| 31 | `SCRYPT_COST` | N = 2^14. |
| 32 | `SCRYPT_BLOCK_SIZE` | r = 8. |
| 33 | `SCRYPT_PARALLELISM` | p = 1. |
| 34 | `SALT_BYTES` | 16. |
| 35 | `KEY_BYTES` | 32. |
| 36 | `SCRYPT_MAX_MEMORY_BYTES` | 64 MiB cap so hostile stored parameters cannot exhaust memory. |
| 39-48 | `PasswordHasher` (Protocol) | `hash`, `verify`. |
| 51-52 | `_encode` | base64. |
| 55-109 | `ScryptPasswordHasher` | `hash` 58-71 → `scrypt$N$r$p$<salt b64>$<key b64>`; `verify` 73-89 parses, re-derives with stored params, `hmac.compare_digest`, returns False on any malformed hash; `_derive` 91-109. |

**Used by:** `app/auth/factory.py:143`, `app/auth/login_service.py`, `scripts/hash_password.py`, `scripts/manage_control_db.py`, tests. **Depends on:** stdlib only.

### `app/auth/refresh_service.py` (170 lines)
**Purpose:** Starts, renews (rotates) and ends login sessions on top of the refresh-token store. Re-reads the user and re-applies branch rules on every renewal.

| Lines | Name | What it does |
|---|---|---|
| 59-64 | `IssuedRefreshToken` | Plain token (returned once) + `expires_in`. |
| 67-73 | `RenewedSession` | `principal`, `access`, `refresh`. |
| 76-170 | `RefreshService` | |
| 85-103 | `__init__` | directory, branches, tokens, store, `token_ttl_seconds`, `session_max_seconds`, injectable `clock`, logger. |
| 105-117 | `start(user, requested_branch, session_id)` | Creates `RefreshSession(family_id=session_id, ...)` and issues the first token. |
| 119-142 | `renew(refresh_token)` | See walk-through 4.3. |
| 144-146 | `end(refresh_token)` | Logout: `store.revoke(hash)`. |
| 148-162 | `_current_principal(session)` | Re-reads client and user; inactive/missing → `InvalidRefreshTokenError`; re-runs `build_principal` (branch errors → `InvalidRefreshTokenError`). |
| 164-170 | `_issue(session, now)` | TTL = `max(1, min(token_ttl, session_start + session_max - now))`; new random token; stores its hash. |

**Used by:** `login_service`, `factory`, tests. **Depends on:** `branch_catalog`, `directory`, `errors`, `models`, `refresh_store`, `scope`, `token_service`, `app.logger`.

### `app/auth/refresh_store.py` (205 lines)
**Purpose:** Redis storage of hashed single-use refresh tokens with atomic consume, reuse (theft) detection and per-session revocation markers that are checked on every API request.

| Lines | Name | What it does |
|---|---|---|
| 48 | `REFRESH_TOKEN_BYTES` | 48 bytes = 384 bits. |
| 49-51 | key prefixes | `auth:refresh`, `auth:refresh_used`, `auth:refresh_revoked`. |
| 54-56 | `new_refresh_token()` | `secrets.token_urlsafe(48)`. |
| 59-61 | `new_session_id()` | `uuid4().hex`; becomes the JWT `sid` and the token family id. |
| 64-66 | `hash_refresh_token(token)` | SHA-256 hex; the only form stored. |
| 69-77 | `RefreshSession` | `family_id`, `client_id`, `username`, `requested_branch`, `session_started_at`. No rights stored. |
| 80-85 | `ConsumeOutcome` | `VALID`, `UNKNOWN`, `REUSED`. |
| 88-93 | `ConsumeResult` | outcome + session. |
| 96-117 | `RefreshTokenStore` (Protocol) | `save`, `peek`, `consume`, `revoke`, `is_revoked`. |
| 120-196 | `RedisRefreshTokenStore` | `save` 131-136 (`SET auth:refresh:<hash> <json> EX ttl`); `peek` 138-145 (GET, None if family revoked); `consume` 147-158 (`GETDEL`, needs Redis ≥ 6.2; revoked family → UNKNOWN; else sets used-marker `auth:refresh_used:<hash>`=family for `session_max_seconds`, returns VALID); `revoke` 160-167 (GETDEL then revoke family, or reuse check); `is_revoked` 169-172 (`EXISTS auth:refresh_revoked:<sid>`); `_detect_reuse` 174-180 (used-marker found → revoke family, REUSED); `_revoke_family` 182-184 (`SET auth:refresh_revoked:<family> 1 EX session_max`); `_revoked_key` 186-189; `_decode` 191-196. |
| 199-205 | `_translate_redis_errors()` | Any `RedisError` → `SessionStoreUnavailableError` (fail closed). |

**Used by:** `refresh_service`, `login_service` (`new_session_id`), `app/api/auth.py` (`is_revoked`), `factory`, tests. **Depends on:** `app.auth.errors`, `redis`.

### `app/auth/scope.py` (69 lines)
**Purpose:** Branch-scope rules: a requested branch can only narrow rights; users with no rights are refused; scope must fit in a token.

| Lines | Name | What it does |
|---|---|---|
| 32 | `MAX_BRANCHES_IN_TOKEN` | 100. |
| 33 | `_BRANCH_PATTERN` | `^[A-Za-z0-9]{1,10}$`. |
| 36-54 | `resolve_scope(user, branch_id, branches)` | With branch: pattern check (41-42), must be in user's rights unless all-branch (43-44), must be open in `DIM_BRANCH` (45-46) → `(BRANCHES, (branch_id,))`. Without: all-branch → `(ALL, ())` (48-49); no rights → `BranchNotPermittedError` (50-51); > 100 → `TooManyBranchesError` (52-53); else sorted list (54). |
| 57-69 | `build_principal(user, branch_id, branches, session_id)` | Wraps the result into a `Principal`. |

**Used by:** `login_service:128`, `refresh_service:158`, tests. **Depends on:** `branch_catalog`, `directory`, `errors`, `models`.

### `app/auth/sqlserver_directory.py` (118 lines)
**Purpose:** Read-only SQL Server implementation of `UserDirectory` against the `control` schema, plus a fail-closed stand-in when the control DB is not configured.

| Lines | Name | What it does |
|---|---|---|
| 33 | `_CLIENT_SQL` | `SELECT client_id, is_active FROM control.client WHERE client_id = :client_id`. |
| 34-40 | `_USER_SQL` | User row by `(client_id, username)`. |
| 41-47 | `_BRANCHES_SQL` | Branch codes by `(client_id, user_id)`, ordered. |
| 50-102 | `SqlServerUserDirectory` | `find_client` 56-65, `find_user` 67-94 (two queries on one connection), `ping` 96-102 (`SELECT 1`); `SQLAlchemyError` → `DirectoryUnavailableError`. |
| 105-118 | `UnconfiguredUserDirectory` | Every method raises `DirectoryUnavailableError` (login → 503, `/readyz` control_db → unavailable). |

Note: matching of `client_id`/`username` is whatever the SQL Server collation does (usually case-insensitive), while the throttle key is lowercased (`login_service.py:115`).

**Used by:** `factory`, `tests/test_sqlserver_directory.py` (SQLite). **Depends on:** `directory`, `errors`, `sqlalchemy`.

### `app/auth/throttle.py` (113 lines)
**Purpose:** Brute-force protection: counts failed logins per lowercased `client:username` in Redis and locks after a limit.

| Lines | Name | What it does |
|---|---|---|
| 36 | `KEY_PREFIX` | `auth:login_failures`. |
| 39-52 | `LoginThrottle` (Protocol) | `retry_after`, `record_failure`, `reset`. |
| 55-113 | `RedisLoginThrottle` | `__init__` 62-72; `from_settings` 74-79 (`LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS`); `retry_after` 81-91 (count < max → 0, else remaining TTL ≥ 1); `record_failure` 93-101 (`INCR`, sets `EXPIRE lockout` on the 1st failure and at/after the limit); `reset` 103-108 (`DEL`); `_redis_key` 110-113. All Redis errors are logged and ignored (fail open). |

**Used by:** `login_service`, `factory`, `tests/test_login_throttle_and_guard.py`. **Depends on:** `app.config`, `app.logger`, `app.memory.redis_client`, `redis`.

### `app/auth/token_service.py` (188 lines)
**Purpose:** Validates the JWT configuration, signs access tokens and verifies them (algorithm pinned, required claims, claim consistency).

| Lines | Name | What it does |
|---|---|---|
| 49 | `logger` | `ConsoleLogger(name="Token_Service")`. |
| 51 | `SYMMETRIC_ALGORITHMS` | HS256/384/512. |
| 52 | `ASYMMETRIC_ALGORITHMS` | RS256/384/512, ES256/384/512. |
| 53 | `MIN_SYMMETRIC_KEY_CHARS` | 32. |
| 54 | `EPHEMERAL_KEY_BYTES` | 48 (dev random key). |
| 55 | `DEVELOPMENT_ENV` | `"development"`. |
| 56 | `REQUIRED_CLAIMS` | `exp, iat, iss, aud, sub, tid, sid`. |
| 57 | `_BRANCH_PATTERN` | `^[A-Za-z0-9]{1,10}$`. |
| 60-70 | `TokenSettings` | algorithm, signing/verifying key, issuer, audience, ttl, leeway. |
| 73-78 | `IssuedToken` | `access_token`, `expires_in`. |
| 81-119 | `build_token_settings(settings)` | See 4.2. |
| 122-188 | `TokenService` | `issue` 128-147; `verify` 149-163; `_principal_from` 165-188. |

**Used by:** `factory`, `login_service`, `refresh_service`, `app/api/auth.py`, tests. **Depends on:** `app.auth.errors`, `app.auth.models`, `app.config`, `app.logger.console`, `jwt` (PyJWT).

### `app/security/__init__.py` (36 lines)
**Purpose:** Re-exports `InputSanitizer`, `PIIDetector`, `PIIMatch`, `SanitizedInput`, `SecurityPipeline`, `SecurityViolationException`, `ViolationType` (imports 18-26, `__all__` 28-36). Importing the package imports `pipeline`, which imports `guard_client` (loads protoc stubs).

**Used by:** `tests/test_security.py`. **Depends on:** the four sibling modules.

### `app/security/guard_client.py` (150 lines)
**Purpose:** Process-wide singleton gRPC client for the remote LLM Guard server: TLS with a pinned self-signed certificate plus a bearer token per call; `scan_input` and `scan_output`.

| Lines | Name | What it does |
|---|---|---|
| 37-42 | stub import | Temporarily puts `app/security/generated` on `sys.path` to import `analytics_guard_pb2` / `_grpc`. |
| 45-46 | `SecurityException` | Declared, not raised anywhere in scope. |
| 49-150 | `AnalyticsGuardClient` | |
| 52 | `_instance` | Singleton slot. |
| 54-100 | `__new__` | First call: reads cert from `LLM_GUARD_CERT_PATH` (61-65); if missing, tries `<repo>/server.crt` (66-74); if still missing logs a warning and uses empty root certs (75-79), so calls will fail; builds `ssl_channel_credentials` (81) + `access_token_call_credentials(LLM_GUARD_GRPC_TOKEN)` (84-85) composite (87-89); `secure_channel(LLM_GUARD_GRPC_URL, ..., ssl_target_name_override="localhost")` (91-95); `timeout` from `LLM_GUARD_GRPC_TIMEOUT` (96-98); stub (99). Channel connects lazily. |
| 102-123 | `scan_input(user_query, timeout=None)` | `ScanInput(InputRequest{user_query, request_id=uuid4})` → `(allowed, sanitized_text, reason)`; `DEADLINE_EXCEEDED` → `TimeoutError`; other `RpcError` → `ConnectionError`. |
| 125-150 | `scan_output(user_query, model_output, timeout=None)` | Same for `ScanOutput(OutputRequest{...})`. |

**Used by:** `app/security/pipeline.py:49`, `app/validator/llm_output_validator.py:68`, `app/api/health.py:100-103`. **Depends on:** `app.config`, `app.logger.console`, generated stubs, `grpc`.

### `app/security/generated/*` (protoc output)
`analytics_guard_pb2.py` (50 lines), `analytics_guard_pb2_grpc.py` (200 lines), `__init__.py` (1 line). Generated by `protoc`/`grpc_tools` from `proto/analytics_guard.proto` (header says "DO NOT EDIT", protobuf runtime 7.35.1 is validated at import). Regenerate after editing the proto, e.g. `python -m grpc_tools.protoc -I proto --python_out=app/security/generated --grpc_python_out=app/security/generated proto/analytics_guard.proto`. The `_grpc` module does a top-level `import analytics_guard_pb2`, which is why `guard_client.py:37-42` patches `sys.path`.

### `proto/analytics_guard.proto` (35 lines)
**Purpose:** Contract with the LLM Guard server (a separate service, not in this repo).

| Lines | Name | What it does |
|---|---|---|
| 5-9 | `service AnalyticsGuard` | `ScanInput`, `ScanOutput`, `Health`. |
| 11-14 | `InputRequest` | `user_query`, `request_id`. |
| 16-20 | `OutputRequest` | `user_query`, `model_output`, `request_id`. |
| 22-28 | `GuardResponse` | `allowed`, `sanitized_text`, `reason`, `scanner_results` map, `risk_scores` map. |
| 30, 32-35 | `HealthRequest` / `HealthResponse` | `healthy`, `version`. |

The client uses only `allowed`, `sanitized_text`, `reason`; `Health` RPC, `scanner_results` and `risk_scores` are unused (readiness uses `channel_ready_future` instead).

### `app/security/models.py` (49 lines)
**Purpose:** Shared security types, no logic.

| Lines | Name | What it does |
|---|---|---|
| 21-22 | `SecurityViolationException` | Raised on a rejected (or unscannable, fail-closed) input. |
| 25-32 | `PIIMatch` | entity type, value, start/end. |
| 35-42 | `SanitizedInput` | raw, sanitized, `pii_matches`, `is_injection_detected` (the last two are no longer filled). |
| 45-49 | `ViolationType` | `INPUT_VIOLATION`, `OUTPUT_VIOLATION`. |

**Used by:** `pipeline`, `pii`, agent nodes `security_node`, `security_fallback_node`, `output_sanitization_node`, tests.

### `app/security/pii.py` (64 lines)
**Purpose:** Local regex PII detector/redactor. **Not used in the live request path** (only re-exported and tested).

| Lines | Name | What it does |
|---|---|---|
| 24-64 | `PIIDetector` | `PATTERNS` 27-36 (EMAIL, PHONE, SSN, CREDIT_CARD, IPV4, API_KEY); `detect` 38-54 → list of `PIIMatch`; `redact` 56-64 → `[REDACTED_<TYPE>]`. |

### `app/security/pipeline.py` (94 lines)
**Purpose:** Input security pipeline: sends the raw user question to LLM Guard and returns a `SanitizedInput` or raises `SecurityViolationException`.

| Lines | Name | What it does |
|---|---|---|
| 35-94 | `SecurityPipeline` | `__init__` 38-50 (logger, singleton guard client, `fail_open` from `LLM_GUARD_FAIL_OPEN` unless given; the local sanitizer/PII hooks are commented out at 40-41, 46-47); `process` 52-94: call Guard (59-60), on exception fail closed (62-67) or open (68-72), on `allowed=False` warn and raise (74-79), log only `describe_text` descriptors (81-87), return `SanitizedInput` (89-94). |

**Used by:** `app/agent/nodes/security_node.py:37,55` (exception → graph routes to `security_fallback_node`). **Depends on:** `app.config`, `app.logger` (incl. `app.logger.redaction.describe_text`), `guard_client`, `models`.

### `app/security/sanitizer.py` (45 lines)
**Purpose:** Local control-character stripper and injection-pattern heuristic. **Not used in the live request path.**

| Lines | Name | What it does |
|---|---|---|
| 21-45 | `InputSanitizer` | `INJECTION_PATTERNS` 24-31 (ignore-previous-instructions, jailbreak words, SQL verbs, and any `--`, `/*`, `*/`, `;`); `sanitize` 33-39 (removes `\x00-\x08\x0B\x0C\x0E-\x1F\x7F`, trims); `detectInjection` 41-45. |

### `app/validator/__init__.py` (19 lines)
**Purpose:** Re-exports `OutputValidator` (line 15, `__all__` 17-19). Production imports `app.validator.llm_output_validator` directly.

### `app/validator/llm_output_validator.py` (90 lines)
**Purpose:** Final answer check: non-empty string, then LLM Guard output scan; fail closed by default.

| Lines | Name | What it does |
|---|---|---|
| 34-90 | `OutputValidator` | `__init__` 37-54 (`fail_open` from `LLM_GUARD_FAIL_OPEN` unless given); `validate` 56-61 (non-empty `str`); `sanitizeOutput(result, prompt="")` 63-90: invalid → `ValueError` (65-66); `scan_output(prompt, result)` (68-71); exception → fail closed `ValueError` (73-78) or fail open pass-through (79-83); rejected → `ValueError` with reason (85-87); return Guard's sanitized text (89-90). |

**Used by:** `app/agent/nodes/output_sanitization_node.py:38,71` (a `ValueError` → `OUTPUT_VIOLATION` → `security_fallback_node`), `tests/test_output_validator.py`. **Depends on:** `app.config`, `app.logger`, `app.security.guard_client`.

### `app/validator/models.py` (28 lines)
**Purpose:** `APIResponseData` (18-24) and `SchemaValidationException` (27-28). Not imported anywhere (dead code per its own docstring, lines 10-11).

### `app/config.py` (273 lines)
**Purpose:** All settings (pydantic-settings, read from environment and `.env`), target-preset resolution for Guard URL and SQL server, cached `get_settings()`.

| Lines | Name | What it does |
|---|---|---|
| 54 | `load_dotenv()` | Pushes `.env` into `os.environ` (LangChain reads `LANGCHAIN_*` from there). Must stay before the pydantic imports (56-57). |
| 62-65 | `HOST_MY_LAPTOP`, `HOST_OFFICE_LAPTOP`, `HOST_GPU_SERVER`, `HOST_DATABASE_SERVER` | Hard-coded internal IP addresses used by the presets. |
| 67-72 | `NETWORK_HOSTS` | Name → IP dict (not referenced anywhere else). |
| 75-267 | `Settings` | Every field is listed in section 5. `model_config` 78-82: `.env`, UTF-8, `extra="ignore"`. |
| 231-262 | `resolve_network_targets` | `model_validator(mode="after")`: fills `LLM_GUARD_GRPC_URL` from `LLM_GUARD_TARGET` and `SQL_SERVER` from `DATABASE_TARGET` when they are empty (explicit values win). |
| 270-273 | `get_settings()` | `lru_cache`d `Settings()`. Tests must call `get_settings.cache_clear()` after changing env. |

**Used by:** nearly every module. **Depends on:** `pydantic`, `pydantic_settings`, `python-dotenv`.

### `app/startup_checks.py` (83 lines)
**Purpose:** In production only, collect every unsafe setting and refuse to start, listing all problems at once.

| Lines | Name | What it does |
|---|---|---|
| 28 | `PRODUCTION_ENV` | `"production"`. |
| 29 | `ADMIN_LOGIN_NAMES` | `{"sa"}`. |
| 30 | `ANY_ORIGIN` | `"*"`. |
| 33-34 | `StartupConfigurationError` | Raised to stop start-up. |
| 37-73 | `production_problems(settings)` | Returns `[]` unless `APP_ENV=production`; otherwise the list in 4.14. |
| 76-83 | `enforce_production_settings(settings)` | Raises with a bullet list if any problem. |

**Used by:** `app/api/main.py:129`, `tests/test_startup_checks.py`. **Depends on:** `app.api.rate_limit.parse_rate_limit`, `app.config`.

### `database/control/001_control_schema.sql` (65 lines)
DDL for the control database, run once by a DBA (never by the app). `control` schema (11); `control.client` (14-22: `client_id` PK VARCHAR(64), `display_name`, `is_active`, `created_at`); `control.app_user` (25-41: PK `(client_id, user_id)`, unique `(client_id, username)`, `password_hash` VARCHAR(255) in `scrypt$…` format, `is_active`, `all_branches`, FK to client); `control.user_branch_right` (43-54: PK `(client_id, user_id, branch_code)`, FK to user). Lines 56-65 (commented) show creating the least-privilege `infinity_control_reader` login with `GRANT SELECT ON SCHEMA::control` only.

### `database/control/inspect_control.sql` (68 lines)
Read-only queries for operators: tables in schema (9-13), clients with user counts (15-19), users with scope, first 14 characters of hash and branches (21-28), head-office vs branch counts (30-36), branch rights (38-41), users with no way to log in (43-48), conversation log per client (50-54), latest 20 turns (56-60), permissions of `infinity_control_reader`/`infinity_app_reader` (62-68).

### `database/control/manage_users.sql` (88 lines)
Manual admin script (run as admin login). Section A (22-61): add a user with safety `THROW`s: unknown client (33-34), hash not `scrypt$…` (35-36), duplicate (37-38), no branches (39-40), branch not active in `dbo.DIM_BRANCH` (41-45); inserts in a transaction (47-55). Sections B-H (63-88, commented one-liners): change password (65-66), (de)activate user (68-70), grant/revoke branch (72-74), all-branches on/off (76-77), delete user (79-81), add client (83-85, also add to `DATA_SOURCE_CLIENT_IDS`), deactivate client (87-88). The Python CLI `scripts/manage_control_db.py` does the same with prompts.

---

## 4. How each feature is implemented

### 4.1 Login
1. `POST /api/auth/login` → pydantic validates `LoginRequest` (`app/api/models.py:40-49`): client id pattern/length, username ≤ 100, password ≤ 256 as `SecretStr`, optional branch ≤ 10 alphanumerics. Bad shape → 422.
2. `login` (`app/api/main.py:164-189`) runs `AuthService.login` in a threadpool, unwrapping the password only here (`app/api/main.py:172`).
3. `AuthService.login` (`app/auth/login_service.py:90-140`):
   - 113-114: second shape check of client id/username → `InvalidCredentialsError`.
   - 115-116: throttle key `"<client lower>:<username lower>"`; `_reject_if_locked` (153-157) asks `RedisLoginThrottle.retry_after` (`app/auth/throttle.py:81-91`). Locked → `TooManyAttemptsError` → 429 with `Retry-After`. No DB call happens while locked, and locked attempts are not counted.
   - 118 → `_authenticate` (159-171): `find_client` (`app/auth/sqlserver_directory.py:56-65`), `find_user` only when the client row exists (67-94: user row + branch rights). The scrypt verify ALWAYS runs: against the real hash or the decoy hash made at `login_service.py:88`, so response time does not reveal whether the client/user exists. Success only if client active, user active, password ok.
   - 119-124: failure → `record_failure` (`throttle.py:93-101`) + warning log with client and username only → `InvalidCredentialsError` (401, same for all reasons).
   - 125: success → `reset` the counter.
   - 127: `new_session_id()` (`refresh_store.py:59-61`).
   - 128: `build_principal` → `resolve_scope` (`app/auth/scope.py:36-54`), branch narrowing rules: a requested branch must match the pattern, be in the user's rights (unless `all_branches`) and be open in `DIM_BRANCH` (`branch_catalog.py:55-62`), result scope `BRANCHES` with that one branch. Without a request: all-branch user → `ALL`; branch user → sorted list; no rights → 403; more than 100 → 403 `TooManyBranchesError` (log in with a specific branch).
   - 129: `RefreshService.start` stores the first refresh token (see 4.3).
   - 139: `TokenService.issue` signs the access token.
4. `_token_response` (`main.py:224-237`) returns the `TokenResponse`. The middleware adds `Cache-Control: no-store` on `/api/auth/*`.

**Password hashing** (`app/auth/password.py`): `hash` (58-71) uses a random 16-byte salt and scrypt N=16384, r=8, p=1, 32-byte key, stored as `scrypt$16384$8$1$<salt>$<key>`. `verify` (73-89) reads the parameters from the stored value (so cost can be raised later without breaking old hashes), with a 64 MiB memory cap (`_derive` 91-109), and compares with `hmac.compare_digest`. Hashes are created by `python -m scripts.hash_password` or `scripts/manage_control_db.py`.

**Throttling/lockout details** (`app/auth/throttle.py`): key `auth:login_failures:<client>:<username>`. First failure sets the key's expiry to `LOGIN_LOCKOUT_SECONDS` (default 900), so failures are counted within a 15-minute window from the first one. When the count reaches `LOGIN_MAX_FAILED_ATTEMPTS` (default 5) the expiry is reset to the full lockout and `retry_after` returns the remaining TTL. Success deletes the key. Redis down → throttle silently allows (logged error).

### 4.2 Access token creation and verification
- **Configuration validation** `build_token_settings` (`app/auth/token_service.py:81-119`), called once by `get_token_service` at import of `main.py` (`main.py:155`):
  - 83-85: algorithm must be one of HS256/384/512, RS256/384/512, ES256/384/512.
  - 87-95: empty `JWT_SIGNING_KEY` is allowed only when `APP_ENV=development` and the algorithm is HS*; then a random per-process key is generated with a warning (tokens die on restart and are not valid across workers).
  - 97-102: HS* keys must be ≥ 32 characters; verifying key = signing key.
  - 103-106: RS*/ES* need `JWT_VERIFYING_KEY` (PEM public key); `JWT_SIGNING_KEY` is then the PEM private key.
  - 108-109: `ACCESS_TOKEN_TTL_SECONDS` > 0.
- **Issue** `TokenService.issue` (128-147): refuses a principal without `session_id` (130-131). Claims: `iss` (`JWT_ISSUER`), `aud` (`JWT_AUDIENCE`), `sub` (user id), `tid` (client id), `name`, `scope`, `brs` (branch list), `sid` (login session id), `iat`, `exp` (= now + TTL), `jti` (random). Signed with `jwt.encode` using the configured algorithm.
- **Verify** `TokenService.verify` (149-163): `jwt.decode` with `algorithms=[configured]` (algorithm pinned, the token header cannot pick `none` or switch HS/RS), audience, issuer, leeway `JWT_LEEWAY_SECONDS`, and required claims `exp, iat, iss, aud, sub, tid, sid` (line 56). Any `PyJWTError` → `InvalidTokenError`. Then `_principal_from` (165-188) re-checks: scope is a valid enum, `tid`/`sub`/`sid` non-empty strings, every branch matches `^[A-Za-z0-9]{1,10}$`, and `scope == BRANCHES` exactly when the branch list is non-empty.
- Verification needs no database. The only per-request store lookup is the Redis revocation check in `get_current_user` (4.5).

### 4.3 Refresh token rotation and reuse detection (Redis)
Keys (`app/auth/refresh_store.py:49-51`): `auth:refresh:<sha256>` → session JSON, TTL = token lifetime; `auth:refresh_used:<sha256>` → family id, TTL = session max; `auth:refresh_revoked:<family>` → "1", TTL = session max.

- **Start** (`refresh_service.py:105-117`): `RefreshSession(family_id = session_id, client_id, username, requested_branch, session_started_at=now)`; `_issue` (164-170) makes a 384-bit token, stores only its hash, TTL = `min(REFRESH_TOKEN_TTL_SECONDS, time left in session)` (at least 1).
- **Renew** `RefreshService.renew` (`refresh_service.py:119-142`), called by `POST /api/auth/refresh`:
  1. 121-122: hash the presented token, `peek` (`refresh_store.py:138-145`; returns None if missing or family revoked).
  2. 123-125: not live → call `consume` anyway, so a token that was already used hits `_detect_reuse` (`refresh_store.py:174-180`), which revokes the whole family (theft detection), then 401.
  3. 126-128: absolute session limit: `now - session_started_at >= REFRESH_SESSION_MAX_SECONDS` → 401.
  4. 130: `_current_principal` (148-162) re-reads client and user from the control DB and re-applies branch rules, BEFORE consuming, so a DB outage (503) does not burn the token. Deactivated client/user or lost branch right → 401.
  5. 131-132: `consume` (`refresh_store.py:147-158`) uses `GETDEL` (atomic, Redis ≥ 6.2), so two concurrent renewals with the same token cannot both succeed; marks the hash as used. Anything but `VALID` → 401.
  6. 138-142: new access token + new refresh token in the same family (same `sid`).
- **Effect of reuse:** the revoked marker makes every refresh token of the family unknown (`peek`, `consume` 153-154) AND, because `sid` = family id, `get_current_user` rejects every access token of that session immediately (`app/api/auth.py:70-78`).

### 4.4 Logout
`POST /api/auth/logout` (`main.py:210-216`) → `AuthService.logout` (`login_service.py:149-151`) → `RefreshService.end` (`refresh_service.py:144-146`) → `RedisRefreshTokenStore.revoke` (`refresh_store.py:160-167`): `GETDEL` the token; if it existed, set the family's revoked marker; if not, a used token still revokes its family via `_detect_reuse`; an unknown token does nothing. Always 204 unless Redis is down (503). Access tokens of that session stop working at once (revocation check per request).

### 4.5 `get_current_user` and the `X-Client-Id` check
`app/api/auth.py:53-90`:
1. No `Authorization: Bearer` → 401 "Authentication required" (64-65).
2. `TokenService.verify` (67); any failure → 401 "Could not validate credentials" (68-69). The message never says why.
3. `sessions.is_revoked(principal.session_id)` (71) = one Redis `EXISTS`. Redis error → 503 (72-76, fail closed). Revoked → 401 (77-78).
4. If the request carries `X-Client-Id` and it differs (case-insensitive) from the token's `tid` → warning log with both values and user id, then 403 "Forbidden" (80-89). The header never selects a client; omitting it is fine.
5. Returns `Principal.to_user_context()` (90; `app/auth/models.py:43-51`).

Downstream tenancy: the `UserContext.client_id` goes into the turn config (`main.py:330-338`) and to `get_data_source_resolver().for_client` (`app/tenancy/data_source.py:74-83`), which refuses any non-empty client id not listed in `DATA_SOURCE_CLIENT_IDS`. History reads are filtered by `(client_id, user_id)` via `_owner_of` (`main.py:219-221`).

### 4.6 Rate limiting
`enforce_rate_limit` (`app/api/rate_limit.py:106-119`) is the dependency of `POST /api/chat/quick` and `POST /api/chat/stream` (`main.py:247,318`). It first resolves `get_current_user`, so the identity is `"<client_id>:<user_id>"` from the token. `get_rate_limiter` (97-103) parses `RATE_LIMIT` (default `20/minute`) once per process, or returns None when `RATE_LIMIT_ENABLED=false`. `RedisRateLimiter.check` (80-94) runs `SET rate:<id> 0 EX <window> NX`, `INCR`, `TTL` in one MULTI/EXEC transaction (so a counter always has an expiry); count > limit → 429 with `Retry-After: <ttl>`. Fixed window: up to 2x the limit is possible across a window boundary. Redis down → allowed (fail open, logged).

### 4.7 Request context middleware (request ids, security headers, HSTS)
`RequestContextMiddleware.__call__` (`app/api/middleware.py:58-98`), installed at `main.py:152`:
- Request id: caller's `X-Request-ID` reused if it matches `^[A-Za-z0-9._-]{8,64}$`, else `uuid4().hex` (100-108). Stored in `scope["state"]["request_id"]` and echoed in the response header.
- Every response: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` (42-46, 75-76).
- `Strict-Transport-Security: max-age=31536000; includeSubDomains` only when `APP_ENV=production` (`main.py:152`, middleware 77-78). Only meaningful behind TLS (TLS itself is terminated outside this app).
- `/api/auth*` responses: `Cache-Control: no-store`, `Pragma: no-cache` (79-81).
- Access log (86-98): request id, method, path (no query string), status (500 if the app died before responding), duration ms, client IP. No headers, tokens or bodies.

### 4.8 Health and readiness
- `/healthz` (`app/api/health.py:125-128`): always `{"status":"ok"}` while the process serves.
- `/readyz` (131-142): `ReadinessProbes.run` (66-86) runs `redis` (`PING`), `control_db` (`SELECT 1` through `UserDirectory.ping`; `UnconfiguredUserDirectory` always fails) and `data_db` (`SELECT 1`) in parallel threads; then `_probe_guard` (98-108) waits ≤ 1.5 s for the gRPC channel. HTTP 200 + `status: ready` only if the three required probes pass, else 503 `not_ready`. `llm_guard: up/down` and `chat_available` are informational. Failure reasons go only to the log. Both endpoints are unauthenticated and safe to expose.

### 4.9 Quick questions ("bubbles")
1. Frontend calls `GET /api/chat/quick-questions` (`main.py:240-243`) → 4 `{id, question}` items from `QUICK_QUESTIONS` (`quick_questions_handler.py:37-54`).
2. Click → `POST /api/chat/quick {"question_id":"q1"}` (`main.py:246-275`), rate limited.
3. `execute_quick_question` (`quick_questions_handler.py:99-171`): unknown id → `ValueError` → 404. Data source from `user.client_id` (107-110); unlisted client → "Access Denied" text (HTTP 200). Branch list (80-84): token branches, or all active `DIM_BRANCH` codes for all-branch users. Date (114-115): latest `date_ad` in `vw_MetricSnapshot` for those branches. q1/q2/q3 run `database/quick-questions-answers/q1_total_deposits.sql` / `q2_total_loans.sql` / `q3_cd_ratio.sql`, which filter `branch_code IN :branch_codes` (expanding bound parameter). q4 checks `has_access("001")` and `has_access("002")` (151-153) and then runs `q4_branch_comparison.sql` with only `date_ad`. No rows → "No data is available on <date>."
4. Every outcome (OK or ERROR) is written to the conversation turn log via `DirectTurnLogService.log_quick_question` (`main.py:252-263`).
No LLM and no Guard are involved; the request's id only selects a file.

### 4.10 LLM Guard gRPC client
- **What is scanned:** (a) every chat question, by `SecurityPipeline.process` (`app/security/pipeline.py:52-94`) called from `app/agent/nodes/security_node.py:55`, via `ScanInput`; (b) every final answer, by `OutputValidator.sanitizeOutput` (`app/validator/llm_output_validator.py:63-90`) called from `app/agent/nodes/output_sanitization_node.py:71`, via `ScanOutput` with the user's prompt and the model output. The Guard returns `allowed`, a `sanitized_text` (which replaces the original), and a `reason`.
- **Transport** (`app/security/guard_client.py:54-100`): one process-wide channel; TLS with the server certificate from `LLM_GUARD_CERT_PATH` (default `server.crt`, fallback `<repo>/server.crt`) used as the only trusted root; TLS hostname check forced to `localhost` (`ssl_target_name_override`, line 94), so the Guard's certificate must be issued for `localhost`; bearer token `LLM_GUARD_GRPC_TOKEN` sent as call credentials on every RPC; per-call deadline `LLM_GUARD_GRPC_TIMEOUT` (default 5 s). Address: `LLM_GUARD_GRPC_URL`, or derived from `LLM_GUARD_TARGET` (`app/config.py:235-246`: `gpu_server`→`<gpu host>:50050`, `office_laptop`→`<office host>:50051`, `tunneled`/`local`→`127.0.0.1:50050`, `my_laptop`→`<laptop host>:50050`, anything else→gpu server).
- **Errors:** deadline → `TimeoutError`, other gRPC errors → `ConnectionError` (113-123, 140-150).
- **Fail closed vs open:** `LLM_GUARD_FAIL_OPEN=false` (default): an unreachable Guard makes the input pipeline raise `SecurityViolationException` (`pipeline.py:62-67`) and the output validator raise `ValueError` (`llm_output_validator.py:73-78`); the graph then answers with the fixed `security_fallback_node` text. `true`: logs an error and lets unscanned text through (`pipeline.py:68-72`, `llm_output_validator.py:79-83`). A real rejection (`allowed=false`) always blocks. Production start-up refuses `LLM_GUARD_FAIL_OPEN=true` (`app/startup_checks.py:48-49`).

### 4.11 PII redaction / sanitizer / security pipeline
- The live pipeline is ONLY the remote Guard (4.10). Raw user text is never logged: `pipeline.py:77,84-85` log `describe_text(...)` descriptors (`app/logger/redaction.py`).
- `PIIDetector` (`app/security/pii.py:24-64`) and `InputSanitizer` (`app/security/sanitizer.py:21-45`) are local heuristics that are exported and unit-tested but not called by the request path (their hooks are commented out in `pipeline.py:40-41,46-47` and `llm_output_validator.py:30-31,39-40,44-45`). PII redaction of answers therefore depends on the Guard server's output scanners.

### 4.12 LLM output validator
See `app/validator/llm_output_validator.py:63-90`: non-empty string check → Guard `ScanOutput` → return sanitized text, or `ValueError` on empty output, rejection, or (fail closed) Guard outage. In the graph, `output_sanitization_node` catches the `ValueError` (`app/agent/nodes/output_sanitization_node.py:76`) and sets `security_violation = OUTPUT_VIOLATION`, routing to `security_fallback_node`. Only these nodes' text is streamed (`main.py:114-116`), so a blocked answer never reaches the user.

### 4.13 Input size limits
`ChatRequest._bounded_message` (`app/api/models.py:85-95`) trims and rejects empty or > `MAX_CHAT_MESSAGE_CHARS` (2000) → 422, before the Guard (whose models run out of GPU memory on long text, `app/config.py:173-176`).

### 4.14 Production startup checks (what makes the app refuse to start)
At import of `app/api/main.py`, in this order:
1. Missing `LANGCHAIN_PROJECT` → pydantic validation error (required field, no default, `app/config.py:110`). Applies in every environment.
2. `enforce_production_settings` (`main.py:129`; `app/startup_checks.py:37-73`), only when `APP_ENV=production`, collects all of:
   - `CORS_ALLOWED_ORIGINS` empty or containing `*` (43-47);
   - `LLM_GUARD_FAIL_OPEN=true` (48-49);
   - `SQL_USER` is `sa` (50-51);
   - any of `CONTROL_SQL_DB`, `CONTROL_SQL_USER`, `CONTROL_SQL_PASSWORD` missing (52-55);
   - `DATA_SOURCE_CLIENT_IDS` empty (56-57);
   - `CONVERSATION_LOG_ENABLED=false` (58-59); else `SQL_AUDIT_USER`/`SQL_AUDIT_PASSWORD` missing (60-61); else `SQL_AUDIT_USER` is `sa` (62-63);
   - `ENABLE_API_DOCS=true` (64-65);
   - `API_WORKERS < 1` (66-67);
   - `RATE_LIMIT_ENABLED` and `RATE_LIMIT` unparsable (68-72).
3. `get_token_service()` (`main.py:155`): `AuthConfigurationError` for an unsupported algorithm, missing key outside development (or for RS/ES at all), HS key < 32 chars, missing verifying key for RS/ES, or TTL ≤ 0 (`token_service.py:81-119`).
4. `validate_redis_settings` (`main.py:156`; `app/memory/redis_client.py:44-54`): outside development `REDIS_URL` must contain a password (only a warning when it is not `rediss://`).
NOT checked at start-up: `LLM_GUARD_GRPC_TOKEN` being set, the Guard certificate existing (only a warning, `guard_client.py:76-78`), refresh-session lifetimes (checked lazily at first login, `factory.py:128`), `LOGIN_*` values.

### 4.15 CORS and API docs toggling
- CORS (`main.py:119-125,144-150`): origins = comma list in `CORS_ALLOWED_ORIGINS`; if empty, development allows `*`, other environments allow none; production refuses `*`/empty at start-up. `allow_credentials=False` (tokens are in the `Authorization` header, never cookies); all methods and headers allowed.
- Docs (`main.py:130-141`): `ENABLE_API_DOCS` true/false wins; unset → on only in development. When off, `/docs`, `/redoc`, `/openapi.json` return 404. Production refuses `ENABLE_API_DOCS=true`.

---

## 5. Configuration reference (`app/config.py`)

All fields belong to `Settings` (`app/config.py:75-267`) and are read from environment variables or `.env` (same names). "In .env.example" shows whether the template (`.env.example`) lists it. Secret values must never be committed.

| Setting | Default | What it controls | Line | In .env.example |
|---|---|---|---|---|
| `PRIMARY_LLM_PROVIDER` | `""` | Main model provider (`app/llm/service.py`). | 85 | yes |
| `PRIMARY_LLM_MODEL` | `""` | Main model name. | 86 | yes |
| `PRIMARY_LLM_API_KEY` | `""` | Secret. API key of the main model. | 87 | yes |
| `PRIMARY_LLM_ENDPOINT` | `None` | Optional custom endpoint/base URL. | 88 | no |
| `SECONDARY_LLM_PROVIDER` | `""` | Fallback model provider; empty = no fallback (warning). | 92 | yes |
| `SECONDARY_LLM_MODEL` | `""` | Fallback model name. | 93 | yes |
| `SECONDARY_LLM_API_KEY` | `""` | Secret. Fallback API key. | 94 | yes |
| `SECONDARY_LLM_ENDPOINT` | `None` | Optional fallback endpoint. | 95 | no |
| `PRESENTER_LLM_PROVIDER` | `"openrouter"` | Presenter role. Not referenced by any code in `app/` or `scripts/` (grep). | 98 | yes |
| `PRESENTER_LLM_MODEL` | `"gpt-4o-mini"` | Same, unused. | 99 | yes |
| `PRESENTER_LLM_API_KEY` | `""` | Secret, unused. | 100 | yes |
| `CLASSIFIER_LLM_PROVIDER` | `"openrouter"` | Intent classifier provider (`app/agent/nodes/intent_classifier_node.py`). | 103 | yes |
| `CLASSIFIER_LLM_MODEL` | `"gpt-4o-mini"` | Intent classifier model. | 104 | yes |
| `CLASSIFIER_LLM_API_KEY` | `""` | Secret. Classifier key. | 105 | yes |
| `LANGCHAIN_TRACING_V2` | `False` | LangSmith tracing switch (read by LangChain from `os.environ`). | 108 | yes |
| `LANGCHAIN_API_KEY` | `""` | Secret. LangSmith key. | 109 | yes |
| `LANGCHAIN_PROJECT` | **required, no default** | LangSmith project; missing = app does not start. | 110 | yes |
| `LLM_GUARD_TARGET` | `"gpu_server"` | Preset used to derive `LLM_GUARD_GRPC_URL` (231-246). | 114 | yes |
| `LLM_GUARD_GRPC_URL` | `""` (derived) | `host:port` of the Guard; explicit value wins over the preset. | 115 | no |
| `LLM_GUARD_GRPC_TOKEN` | `""` | Secret. Bearer token sent to the Guard. | 116 | yes |
| `LLM_GUARD_GRPC_TIMEOUT` | `5.0` | Seconds per Guard call. | 117 | yes |
| `LLM_GUARD_CERT_PATH` | `"server.crt"` | Guard's self-signed TLS certificate (trusted root). | 118 | yes |
| `APP_ENV` | `"development"` | `development` relaxes checks; `production` enables start-up checks and HSTS. | 121 | yes |
| `LOG_LEVEL` | `"INFO"` | Declared but not read by any code in `app/` (grep). | 122 | yes |
| `API_HOST` | `"0.0.0.0"` | Bind address for `python -m app.api.main`. | 123 | yes |
| `API_PORT` | `8090` | Port (also used by launch scripts). | 124 | yes |
| `API_WORKERS` | `1` | Worker processes started by `scripts/launch_main.sh`, `scripts/run_api.sh`. | 126 | yes |
| `ENABLE_API_DOCS` | `None` | Swagger/ReDoc/OpenAPI on/off; None = dev only. | 128 | commented |
| `CORS_ALLOWED_ORIGINS` | `""` | Comma-separated browser origins. | 133 | yes |
| `JWT_ALGORITHM` | `"HS256"` | Access token algorithm (HS/RS/ES 256/384/512). | 138 | no |
| `JWT_SIGNING_KEY` | `""` | Secret. HS shared secret (≥ 32 chars) or RS/ES PEM private key. | 139 | yes |
| `JWT_VERIFYING_KEY` | `""` | PEM public key for RS/ES. | 140 | no |
| `JWT_ISSUER` | `"infinity-api"` | `iss` claim. | 141 | no |
| `JWT_AUDIENCE` | `"infinity-chat"` | `aud` claim. | 142 | no |
| `ACCESS_TOKEN_TTL_SECONDS` | `900` | Access token lifetime. Also the delay before rights changes reach a signed-in user. | 143 | yes |
| `JWT_LEEWAY_SECONDS` | `10` | Allowed clock skew when verifying. | 144 | no |
| `REFRESH_TOKEN_TTL_SECONDS` | `3600` | Inactivity lifetime of one refresh token. | 149 | yes |
| `REFRESH_SESSION_MAX_SECONDS` | `43200` | Absolute session length from login; also TTL of used/revoked markers. Must be ≥ refresh TTL. | 150 | yes |
| `LOGIN_MAX_FAILED_ATTEMPTS` | `5` | Failures before lockout. | 153 | no |
| `LOGIN_LOCKOUT_SECONDS` | `900` | Lockout length and failure-count window. | 154 | no |
| `CONTROL_SQL_SERVER` | `""` | Control DB host; empty = same as `SQL_SERVER`. | 158 | yes |
| `CONTROL_SQL_DB` | `""` | Control DB name. | 159 | yes |
| `CONTROL_SQL_USER` | `None` | Read-only login for the control DB. | 160 | yes |
| `CONTROL_SQL_PASSWORD` | `None` | Secret. Its password. | 161 | yes |
| `DATA_SOURCE_CLIENT_IDS` | `""` | Comma list of clients whose data is in the configured data DB; others are refused. | 167 | yes |
| `LLM_GUARD_FAIL_OPEN` | `False` | Let unscanned text through when the Guard is unreachable (dev only). | 171 | yes |
| `MAX_CHAT_MESSAGE_CHARS` | `2000` | Max chat message length after trim. | 176 | yes |
| `RATE_LIMIT` | `"20/minute"` | Per-user limit on `/api/chat/quick` + `/api/chat/stream`. | 181 | yes |
| `RATE_LIMIT_ENABLED` | `True` | Rate limiter on/off. | 182 | yes |
| `CACHE_TTL_SECONDS` | `300` | Cache TTL in `app/services/copomis_data_service.py`. | 183 | no |
| `MAX_RETRIES` | `3` | Agent retry cap (`app/agent/graph.py`, `result_validator_node`). | 184 | no |
| `MAX_TOOL_RETRIES` | `3` | Tool retry cap (graph, fallback, persist, result validator nodes). | 185 | no |
| `MAX_TOTAL_TOOL_CALLS` | `6` | Total tool-call cap (graph, graceful fallback). | 186 | no |
| `MAX_TOOL_CALLS_PER_TURN` | `5` | Tool calls actually executed per question (`tool_execution_node`). | 188 | commented |
| `MAX_TOOL_RESULT_ROWS` | `30` | Rows kept per tool result sent to the model. | 191 | commented |
| `MAX_TOOL_RESULT_CHARS` | `12000` | Characters kept per tool result. | 192 | commented |
| `MAX_PROMPT_CHARS` | `200000` | Upper bound on message text per model call (`app/agent/utils.py`). | 194 | commented |
| `PRIMARY_LLM_TIMEOUT` | `15.0` | Seconds per primary LLM call. | 197 | yes |
| `REPORT_LLM_TIMEOUT` | `45.0` | Seconds per primary call in the summary report node. | 199 | yes |
| `SECONDARY_LLM_TIMEOUT` | `30.0` | Seconds per fallback LLM call. | 200 | no |
| `LLM_MAX_RETRIES` | `2` | Network retries per provider. | 201 | no |
| `LLM_CIRCUIT_BREAKER_FAILURES` | `3` | Consecutive failures before the circuit opens. | 202 | no |
| `LLM_CIRCUIT_BREAKER_COOLDOWN` | `60.0` | Seconds before a canary retry. | 203 | no |
| `SQL_DIALECT` | `"tsql"` | Intended transpile dialect; not read by any code in `app/` (grep). | 206 | yes |
| `DATABASE_TARGET` | `"database_server"` | Preset for `SQL_SERVER` (248-260). | 210 | yes |
| `SQL_SERVER` | `""` (derived) | Data DB host; explicit value wins. | 211 | no |
| `SQL_DB` | `"INFINITY_120_001"` | Data DB name. | 212 | yes |
| `SQL_DRIVER` | `"ODBC Driver 18 for SQL Server"` | ODBC driver (data, control, audit). | 213 | yes |
| `DB_CONNECT_TIMEOUT_SECONDS` | `5` | DB login timeout (data, control, audit engines). | 216 | no |
| `SQL_USER` | `None` | Data DB read login; None = Windows auth. Must not be `sa` in production. | 219 | yes |
| `SQL_PASSWORD` | `None` | Secret. Its password. | 220 | yes |
| `SQL_AUDIT_USER` | `None` | Write-only login for `dbo.conversation_turns`. | 224 | yes |
| `SQL_AUDIT_PASSWORD` | `None` | Secret. Its password. | 225 | yes |
| `CONVERSATION_LOG_ENABLED` | `True` | Turn logging on/off (must be on in production). | 226 | yes |
| `MODEL_PRICING_FILE` | `"config/model_pricing.json"` | Token price table for cost tracking (`app/usage/factory.py`). | 227 | no |
| `METRIC_DEFINITIONS_FILE` | `"config/metrics.yaml"` | Metric formula definitions (`app/metric_definitions/loader.py`). | 229 | no |
| `REDIS_URL` | `"redis://localhost:6379/0"` | Redis for sessions, throttle, rate limit, memory. Needs a password outside dev; Redis ≥ 6.2. | 265 | yes |
| `SHORT_TERM_MEMORY_TTL_SECONDS` | `86400` | Conversation memory lifetime (`app/memory/redis_memory.py`). | 266 | yes |
| `SHORT_TERM_MEMORY_WINDOW` | `2` | Recent user queries kept in memory. | 267 | yes |

`.env.example` also lists `SQL_ADMIN_USER` / `SQL_ADMIN_PASSWORD` (commented, lines 80-81): these are for operator scripts (`scripts/admin_db.py`), not fields of `Settings`. Note `.env.example` sets `APP_ENV=production` (line 7), so a copied template starts in production mode and runs all start-up checks.

---

## 6. Gotchas, known limitations, security notes, TODOs

**TODO/FIXME:** a grep for `TODO|FIXME|XXX|HACK` in all in-scope files finds none. Open items are stated in docstrings instead (below).

Security / behaviour notes:
1. **Rights changes are not instant.** Deactivating a user/client or removing a branch right takes effect at the next refresh (≤ `ACCESS_TOKEN_TTL_SECONDS`, 15 min), because access tokens are verified without the DB. Logout and refresh-token reuse ARE instant (Redis revocation marker checked per request).
2. **Throttle and rate limiter fail open** when Redis is down (brute-force protection and cost limit are lost; logged as errors). Sessions fail closed, so in practice login also fails (503) when Redis is down, because `RefreshService.start` needs Redis.
3. **Lockout is per client+username, not per IP.** Anyone who knows a username can lock that user out for 15 minutes (denial of service). There is no IP-based limit on `/api/auth/login`.
4. **403 at login returns the error text** (`main.py:184-185`): "Branch is not within your rights", "Branch does not exist or is closed", "User has no branch rights". This only happens after a correct password, so it does not leak to anonymous callers.
5. **Development JWT key** is random per process: with `API_WORKERS > 1` or after a restart, tokens from another process fail with 401.
6. **Guard TLS:** hostname check is forced to `localhost` (`guard_client.py:94`); trust comes only from pinning the self-signed `server.crt`. A missing cert gives only a warning at first use and then every scan fails (→ fail closed). `LLM_GUARD_GRPC_TOKEN` is not checked at start-up; an empty token is sent as-is. The singleton construction in `AnalyticsGuardClient.__new__` is not lock-protected (two threads at first use could build two channels; harmless but wasteful).
7. **Hard-coded internal IP addresses** in `app/config.py:62-65` (network topology, not secrets). Prefer setting `LLM_GUARD_GRPC_URL` and `SQL_SERVER` explicitly in each environment. An unknown preset silently falls back to the GPU server / database server (`config.py:245-246, 259-260`).
8. **Single shared data database.** `SqlServerBranchCatalog` and `_ACTIVE_BRANCHES_SQL` (quick questions) do not filter by client: every client in `DATA_SOURCE_CLIENT_IDS` is assumed to share one `DIM_BRANCH`. A per-client data source (registry) is the documented next step (`app/tenancy/data_source.py` `SingleDatabaseResolver`, `app/auth/branch_catalog.py:18-21`). Row-level `tenant_id` in data tables is "not yet in place" (`docs/auth_and_tenancy.md`).
9. **Empty client id is allowed by the data-source resolver** (`app/tenancy/data_source.py:81`) for the legacy Streamlit demo. API tokens always carry a non-empty `tid` (`token_service.py:175`), so the API path is not affected.
10. **Quick question q4** is hard-coded to branches 001 and 002; users without both get an "Access Denied" text with HTTP 200. Quick-question SQL files are read from disk on every call.
11. **SSE:** the answer arrives as one `token` event per user-visible node, not streamed word by word. A `done` event follows even an `error` event. `API_DOCS.md` omits the `error` event; `data/api_endpoints.md:30` says "word by word".
12. **Readiness:** a down Guard does not make `/readyz` fail (by design: login and history still work). Load balancers will keep sending chat traffic; check `chat_available`.
13. **Dead / unused code:** `TenantMismatchError` (`app/auth/errors.py:65-66`), `SecurityException` (`app/security/guard_client.py:45-46`), `PIIDetector`, `InputSanitizer` (only tests), `app/validator/models.py`, `NETWORK_HOSTS`, and settings `PRESENTER_LLM_*`, `LOG_LEVEL`, `SQL_DIALECT` (no references in `app/`). Proto `Health` RPC and `scanner_results`/`risk_scores` are unused.
14. **Import side effects:** importing `app.api.main` builds the graph and repositories and validates JWT/Redis settings; tests must override dependencies or clear `lru_cache`s (`get_settings`, `get_token_service`, `get_auth_service`, `get_session_store`, `get_rate_limiter`, `get_readiness_probes`).
15. **`get_auth_service` is lazy:** invalid refresh lifetimes only fail at the first login/refresh (`app/auth/factory.py:30-32,128`), as an `AuthConfigurationError` → HTTP 500.
16. **Access token lifetime is not capped by the session maximum:** the last access token issued near `REFRESH_SESSION_MAX_SECONDS` can outlive the session by up to `ACCESS_TOKEN_TTL_SECONDS` (unless logged out).
17. **Stale design doc:** `docs/auth_and_tenancy.md` step 4 says verification has "no database call" (true) but does not mention the per-request Redis revocation check, and its claims table omits `sid`.

---

## 7. "How do I…" recipes

**Add a client (bank).**
`python -m scripts.manage_control_db add-client <client-id> "<Display Name>"` (needs the admin login of `scripts/admin_db.py`), or `database/control/manage_users.sql` section G (line 84). Then add the id to `DATA_SOURCE_CLIENT_IDS` in the API's `.env` and restart; otherwise its users can log in but every data request is refused.

**Add a user.**
`python -m scripts.manage_control_db add-user --client <client> --user-id <id> --username <login> --full-name "<Name>" --branches 001,002` (or `--all-branches` for head office); the password is asked at a hidden prompt and stored as a scrypt hash. SQL alternative: `python -m scripts.hash_password`, paste the hash into `database/control/manage_users.sql` section A (lines 24-30) and run it as admin. The user can log in immediately.

**Give or remove a branch right.**
`python -m scripts.manage_control_db grant-branch --client <c> --username <u> <branch>` / `revoke-branch ...`, or `set-all-branches --on/--off`; SQL sections D/E (`manage_users.sql:72-77`). The branch must be active in `dbo.DIM_BRANCH`. Signed-in users get the change at their next refresh (≤ 15 min). To cut someone off instantly, deactivate them (`set-user-active --inactive`) AND wait for the access token to expire; there is no admin "revoke all sessions of user X" command (session revocation is keyed by session id, `auth:refresh_revoked:<sid>`).

**Rotate the JWT key (HS256).**
Generate ≥ 32 random characters (e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"`), put it in `JWT_SIGNING_KEY` on every worker/host, restart. There is no key-id (`kid`) or dual-key support: all existing access tokens become invalid at once (401); refresh tokens are not JWTs and still work, so clients recover by calling `/api/auth/refresh`. For RS/ES: set `JWT_ALGORITHM`, `JWT_SIGNING_KEY` (PEM private) and `JWT_VERIFYING_KEY` (PEM public).

**Add an endpoint.**
1. Request/response models in `app/api/models.py` with length/pattern limits (use `SecretStr` for secrets).
2. Route in `app/api/main.py` (or a new `APIRouter` included like `health_router` at line 153). Protect it with `user: UserContext = Depends(get_current_user)`, or `Depends(enforce_rate_limit)` if it is expensive. Take client/user/branches ONLY from `user`, never from the body.
3. Run blocking DB work with `await run_in_threadpool(...)`; map domain errors to HTTP codes explicitly; never return exception text.
4. Add tests next to `tests/test_auth_api.py` using dependency overrides.

**Change token lifetimes.**
`.env`: `ACCESS_TOKEN_TTL_SECONDS` (default 900), `REFRESH_TOKEN_TTL_SECONDS` (inactivity, 3600), `REFRESH_SESSION_MAX_SECONDS` (absolute, 43200; must be ≥ refresh TTL, `app/auth/factory.py:96-103`). Restart. Shorter access tokens = faster propagation of rights changes, more refresh calls.

**Change login lockout.**
`LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS`. To unlock a user now: delete Redis key `auth:login_failures:<client lower>:<username lower>`.

**Change the chat rate limit.**
`RATE_LIMIT=<n>/<second|minute|hour>` or `RATE_LIMIT_ENABLED=false`. Counters live under `rate:<client>:<user>`.

**Run locally without the LLM Guard.**
`.env`: `APP_ENV=development`, `LLM_GUARD_FAIL_OPEN=true`. Input and output scans then log an error and pass text through unscanned; `/readyz` will show `llm_guard: down` but `chat_available: true`. Never use this in production (start-up refuses it). Alternatively tunnel to a real Guard: `LLM_GUARD_TARGET=tunneled` (→ `127.0.0.1:50050`), with `server.crt` and `LLM_GUARD_GRPC_TOKEN` set.

**Run locally without a control database.**
Not possible for login: with no `CONTROL_SQL_*` the directory is `UnconfiguredUserDirectory` and login returns 503. Point `CONTROL_SQL_DB` at a database where `database/control/001_control_schema.sql` was run, with a read-only login.

**Regenerate the Guard stubs after changing `proto/analytics_guard.proto`.**
`python -m grpc_tools.protoc -I proto --python_out=app/security/generated --grpc_python_out=app/security/generated proto/analytics_guard.proto` (the Guard server must use the same proto).
