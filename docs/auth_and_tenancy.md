# Authentication and tenancy
nStep-by-step animated walkthrough (sign-in, refresh token, attacks that fail, head office vs branch): open [login-token-walkthrough.html](login-token-walkthrough.html) in a browser. Endpoint descriptions: [../data/api_endpoints.md](../data/api_endpoints.md).

## Flow

1. `POST /api/auth/login` with `client_id`, `username`, `password` and an optional `branch_id`.
2. `AuthService` (`app/auth/login_service.py`) looks the user up in the **control database** by the pair `(client_id, username)`, checks the password hash, the account and client status, and the requested branch against the user's rights.
3. `TokenService` (`app/auth/token_service.py`) signs the claims and the API returns the token in the response body.
4. Every later request sends `Authorization: Bearer <token>`. `get_current_user` (`app/api/auth.py`) verifies signature, expiry, issuer and audience without any database call and builds the `UserContext`.
5. The graph config carries the client id and branch scope to the tools. Each tool (`app/tools/copomis_tools.py`) picks the data source from the client id (`app/tenancy/data_source.py`) and applies the branch filter. With no user context a tool refuses to run.

## Sessions and refresh tokens

- Login returns a short-lived **access token** (15 min) and a **refresh token** (opaque random string, not a JWT).
- Only the SHA-256 hash of a refresh token is stored in Redis (`app/auth/refresh_store.py`). The token itself exists only at the client.
- `POST /api/auth/refresh` rotates: the old refresh token is used up and a new one is returned. Using an old token again revokes the whole session (token-theft detection).
- Every renewal re-reads the user and re-applies the branch rules (`app/auth/refresh_service.py`), so deactivation and removed rights take effect at the next renewal.
- `REFRESH_TOKEN_TTL_SECONDS` (default 3600) is the inactivity limit of one refresh token. `REFRESH_SESSION_MAX_SECONDS` (default 43200) is the absolute limit from the original login.
- Logout (`POST /api/auth/logout`) revokes the session. Redis must be reachable (version 6.2 or newer); without it login and renewal return 503.
- Conversation memory does not depend on any token. After a renewal the same `conversation_id` continues the same chat.

## Token claims

| Claim | Meaning |
|---|---|
| `tid` | Client the user belongs to. The only source of the client after login. |
| `sub` | User id (the id used in logs, memory and conversation history). |
| `name` | Display name, informational. |
| `scope` | `ALL` (every branch of the client) or `BRANCHES`. |
| `brs` | Branch codes when `scope` is `BRANCHES`; empty for `ALL`. |
| `iss`, `aud`, `iat`, `exp`, `jti` | Standard claims. Issuer, audience and expiry are enforced. |

The algorithm is pinned to `JWT_ALGORITHM`; the token header cannot choose another. A scope that disagrees with its branch list is rejected.

## Layers that stop cross-client access

1. **Signature**: an edited token fails verification.
2. **Client from token only**: an `X-Client-Id` header that differs from `tid` returns 403.
3. **Data source from the client id**: a client with no configured data source is refused (`DATA_SOURCE_CLIENT_IDS`).
4. **Branch filter in the tools**, and client-scoped memory keys (`client_<id>:user_<id>:scope_<hash>:conv_<id>`).
5. **Conversation log scoped by client and user**: `dbo.conversation_turns` has a `client_id` column, every write stores it and every history read filters on both `client_id` and `user_id` (`ConversationOwner`, built from the verified token). The same user id at two clients never sees the other's chats.

Not yet in place (needs database work): a `tenant_id` column with row-level security inside the data tables.

## Conversation log (history)

- Table `dbo.conversation_turns` gets a `client_id VARCHAR(64) NOT NULL DEFAULT ''` column and two indexes led by `(client_id, user_id)`: run `database/migration/4_conversation_log_client.sql` (needs ALTER rights, idempotent) **before** deploying this version. Until it has run, the INSERT fails (the answer still reaches the user, the turn is logged as not persisted) and `GET /api/conversations` answers 503.
- Rows written before the migration have `client_id = ''`. They are visible only to sessions without a client (the Streamlit demo). If they all belong to one client, the migration file shows the one-line `UPDATE` that assigns them to it.
- `ConversationTurnRecord.client_id` is a required field, so code cannot write a turn without deciding its client.

## Configuration (`.env`)

| Setting | Notes |
|---|---|
| `JWT_SIGNING_KEY` | Required outside development, at least 32 characters for HS*. In development, if unset, a random per-process key is used (tokens do not survive a restart or work across workers). |
| `JWT_ALGORITHM` | `HS256` default. `RS256`/`ES256` also need `JWT_VERIFYING_KEY`. |
| `ACCESS_TOKEN_TTL_SECONDS` | Default 900. |
| `CONTROL_SQL_DB`, `CONTROL_SQL_USER`, `CONTROL_SQL_PASSWORD` (and optional `CONTROL_SQL_SERVER`) | Control database and its read-only login. `CONTROL_SQL_SERVER` empty means the same server as `SQL_SERVER`. Until the three are set, login returns 503. |
| `DATA_SOURCE_CLIENT_IDS` | Comma-separated clients whose data lives in the configured SQL Server. |
| `REFRESH_TOKEN_TTL_SECONDS`, `REFRESH_SESSION_MAX_SECONDS` | Refresh token inactivity limit and absolute session limit. |
| `CORS_ALLOWED_ORIGINS` | Comma-separated origins. Empty means none outside development. |
| `LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS` | Brute-force lockout per client and username (Redis). |
| `LLM_GUARD_FAIL_OPEN` | `false` (default): when the LLM Guard is unreachable, input and output scans reject the request. Set `true` only for local development without a guard server. |

## Control database

Schema: `database/control/001_control_schema.sql` (not run by the application). Tables: `control.client`, `control.app_user`, `control.user_branch_right`. Store passwords only as hashes produced by `ScryptPasswordHasher` (`app/auth/password.py`).

## Tests

`tests/test_auth_*.py`, `tests/test_tenancy.py`, `tests/test_quick_questions.py`, `tests/test_login_throttle_and_guard.py`. They use in-memory fakes (`tests/auth_support.py`) and SQLite; none touches a real database.

## Setting up the control database

1. **Create the tables.** A DBA runs `database/control/001_control_schema.sql` once against the control database. It creates `control.client`, `control.app_user` and `control.user_branch_right`, and shows the read-only login to create at the bottom.
2. **Put the connection in `.env`** (the file is git-ignored; never commit it):

   ```
   CONTROL_SQL_SERVER=<host of the control SQL Server, or empty for the same server as SQL_SERVER>
   CONTROL_SQL_DB=<control database name>
   CONTROL_SQL_USER=infinity_control_reader
   CONTROL_SQL_PASSWORD=<that login's password>
   JWT_SIGNING_KEY=<random secret, see below>
   DATA_SOURCE_CLIENT_IDS=<comma-separated client ids that share the data database>
   ```

   Generate a signing key with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
3. **Seed a client and a user.** Make a password hash with `python -m scripts.hash_password` (hidden prompt), then insert:

   ```sql
   INSERT INTO control.client (client_id, display_name) VALUES ('himal-bank', 'Himal Bank');
   INSERT INTO control.app_user (client_id, user_id, username, full_name, password_hash, all_branches)
   VALUES ('himal-bank', '0104', 'sita.sharma', 'Sita Sharma', '<hash from the script>', 1);
   -- a branch user instead has all_branches = 0 plus one row per branch:
   -- INSERT INTO control.user_branch_right (client_id, user_id, branch_code) VALUES ('himal-bank', '0105', '014');
   ```

## Conversation memory (Redis)

- Key: `memory:short_term:client_<client>:user_<user>:scope_<hash>:conv_<conversation>`. Each part is percent-encoded, so no part can imitate another.
- The client, user and scope come from the verified token. Only the conversation id comes from the request.
- `scope_<hash>` fingerprints the branch scope. A login with a different scope (narrower branch, revoked rights) starts empty memory and never reloads answers produced for the wider scope.
- Only user questions and final text answers are stored (last 2 questions, 24 h expiry). Tool output and raw rows are never stored.
- The memory is independent of the token. An expired token does not clear it; logging in again with the same scope and sending the same `conversation_id` continues the chat.
- With no thread id the graph runs without memory. It never falls back to a shared key.
- Outside development the API refuses to start if `REDIS_URL` has no password. Use `rediss://:password@host:port/0` for TLS.
- Logs show a short hash of the thread id and the size and hash of user text, never the content.

## Demo and test environment

`python -m scripts.provision_demo` (development only, idempotent) applies the control schema and the `client_id` migration, creates the read-only `infinity_control_reader` login, seeds client `demo` with users mirroring the Streamlit demo users, and fills the control settings in `.env`. `python -m scripts.demo_smoke_test` then checks a running API end to end. See `docs/demo.md`.
