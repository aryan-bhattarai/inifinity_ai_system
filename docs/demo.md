# Running the API for a demo or test session

## What is already set up (development)

- Control schema `control` (3 tables) in `INFINITY_120_001`, plus `client_id` on `dbo.conversation_turns`
  (`database/control/001_control_schema.sql`, `database/migration/4_conversation_log_client.sql`).
- Client `demo` with 46 users copied from the Streamlit demo users: username = the legacy user id, branch
  rights copied. Users holding every active branch are head-office style (`scope ALL`); the others see
  only their own branches. One shared demo password, stored only as scrypt hashes.
- The read-only login `infinity_control_reader` (SELECT on schema `control` only) and the matching
  `CONTROL_SQL_*` / `DATA_SOURCE_CLIENT_IDS` values in `.env`.
- Credentials for the demo accounts are in `docs/demo_accounts.local.md` (git-ignored, never commit it).

All of it is created by `python -m scripts.provision_demo` (development only, safe to re-run).

## Start it

1. **Redis** (sessions and chat memory). A local container is enough:
   `docker start redis-local` (your existing Redis container; it has no password, so keep it on a trusted machine).
   Redis 6.2 or newer is required.
2. **LLM Guard** (input/output security scan). It fails closed: if the guard server cannot be reached,
   chat questions are refused. Start your SSH bridge or guard server (`connect_gpu_server.bat`). Only for
   a local demo without a guard, put `LLM_GUARD_FAIL_OPEN=true` in your own `.env` (never in production).
3. **API**: `run_api.bat` (listens on port 8090). Interactive docs: http://localhost:8090/docs
4. **Check it**: `python -m scripts.demo_smoke_test` (add `--chat` once the guard and LLM providers are reachable).

## A demo flow

1. `POST /api/auth/login` with `{"client_id": "demo", "username": "0001", "password": "<demo password>"}`
   returns an access token (15 min) and a refresh token. `0001` is head-office style (`scope: ALL`).
2. Click Authorize in `/docs` and paste the access token. Try `GET /api/chat/quick-questions` and
   `POST /api/chat/quick` with `{"question_id": "q1"}`.
3. Log in again as `0104` (branch 001 only) and ask q1 again: a different, smaller total. q4 (compare
   branches 001 and 002) is refused for that user.
4. `POST /api/auth/refresh` with the refresh token returns a new pair; the old refresh token then stops
   working, and presenting it a second time ends the session.
5. `POST /api/chat/stream` with `{"message": "What is our total deposit today?"}` streams the agent's answer
   (needs steps 1 and 2 above). `GET /api/conversations` lists that user's past chats.
6. Isolation talking points: the same user id under another client sees none of these chats; an
   `X-Client-Id` header that differs from the token's client returns 403; an edited token returns 401.

## Good to know

- Quick questions and chat both write to the conversation log, tagged with client `demo`.
- Access tokens last 15 minutes. A client refreshes with the refresh token (1 hour idle, 12 hours maximum).
- Rows in `conversation_turns` written before the migration have no client and are visible only to the
  Streamlit demo (which has no client). To show them to `demo` users, see the optional `UPDATE` at the end of
  `database/migration/4_conversation_log_client.sql`.
- The application still connects to the data database as `sa` (`SQL_USER` in `.env`). That login can do
  anything on the server. Replace it with a least-privilege login (SELECT on the views the app reads) before
  any shared or production use.

## Run it on your own laptop (no server needed)

Everything except chat works with only your laptop, Docker and the office network (the SQL Server is
reachable from your laptop directly).

1. Redis: `docker start redis-local`
2. API: `run_api.bat` (or `python -m uvicorn app.api.main:app --port 8090`). `APP_ENV=development` in your
   `.env` keeps the interactive docs on.
3. Open **http://localhost:8090/docs**. Expand `POST /api/auth/login`, Try it out with
   `{"client_id": "demo", "username": "0001", "password": "<demo password>"}`, copy the `access_token` from the
   answer, click **Authorize** (top right) and paste it. Now try `GET /api/chat/quick-questions`,
   `POST /api/chat/quick` (`{"question_id": "q1"}`) and `GET /api/conversations`. Use `0001` (all branches)
   and `0104` (one branch) to see the scope difference. The password is in `docs/demo_accounts.local.md`.
4. Check everything at once: `python -m scripts.demo_smoke_test`
5. Stop it: `stop_api.bat`

**Chat questions** go through the LLM Guard, which runs on the GPU server and is not reachable from your
laptop directly. Two ways:

- **With the real Guard (recommended):** run `connect_guard_only.bat` (an SSH tunnel to the Guard only), set
  `LLM_GUARD_TARGET=tunneled` in your local `.env`, restart the API, and `/readyz` shows `llm_guard: up`. The
  guard token in your `.env` must match the one the Guard server expects.
- **Without the Guard (local demos only):** set `LLM_GUARD_FAIL_OPEN=true` in your local `.env`. Questions are
  then not security-scanned. Never use this on a server.

**Let colleagues on the office network see your laptop's copy** (a stop-gap while the server's firewall is
closed): start the API with `run_api.bat` (it listens on all interfaces), allow inbound TCP 8090 in Windows
Defender Firewall when asked, and send them `http://<your laptop's IP>:8090/docs` (`ipconfig`). It is plain HTTP,
it works only while your laptop is on, and it should carry demo data only.

## Looking at the databases, and adding users from SQL

**What exists (all inside the one database `INFINITY_120_001` on `192.168.50.62`; no new database was created):**

| What | Where | Content |
|---|---|---|
| Control data (who may log in) | schema `control`: `control.client`, `control.app_user`, `control.user_branch_right` | clients, users with password hashes, branch rights |
| Long-term chat memory | `dbo.conversation_turns` (existing table; a `client_id` column and 2 indexes were added) | every question and answer ever asked, with tokens, cost, models, client and user |
| Short-term chat memory | Redis (`redis-local`), keys `memory:short_term:*` | the last 2 questions of each conversation, expiring after 24 hours |
| Sessions and limits | Redis, keys `auth:*` and `rate:*` | refresh tokens (as hashes), login lockouts, rate limits |

The server also holds other per-client databases (`INFINITY_136_001`, `INFINITY_171_001`, ...). The control schema
lives in `INFINITY_120_001` for now; when more clients are onboarded it should move to a database of its own.

**See it:** in SQL Server Management Studio or Azure Data Studio connect to server `192.168.50.62`
(tick *Trust server certificate*) with SQL authentication as the administrator login
(`SQL_ADMIN_USER` / `SQL_ADMIN_PASSWORD` in your local `.env`). The application logins are limited on purpose:
`infinity_app_reader` sees `conversation_turns` but not `control`, `infinity_control_reader` sees only `control`.
Expand *Databases > INFINITY_120_001 > Tables*; the control tables show as `control.app_user` and so on. Then open
`database/control/inspect_control.sql` and run it query by query (read-only). Redis:
`docker exec redis-local redis-cli --scan --pattern "memory:short_term:*"`.

**Add or change users:** open `database/control/manage_users.sql`. Make a password hash with
`python -m scripts.hash_password`, edit the block marked EDIT HERE in section A, and run it as the administrator.
It refuses bad input without changing anything; the new user can log in immediately. Sections B to H (change
password, deactivate, give or take a branch, head-office right, delete, add a client) are single statements you
uncomment one at a time. The command-line alternative needs no hash: `python -m scripts.manage_control_db add-user`.
To copy newly created users from the core system into the control tables, run `python -m scripts.provision_demo`
again (it only adds users that are missing and never changes existing passwords).

## The Streamlit demo page

`run_streamlit.bat` opens http://localhost:8501. It is a small frontend that talks to the API like any real client
(it no longer touches the database itself), so **the API must be running first** (`run_api.bat`).

1. Sign in on the left: client id `demo`, a username such as `0001`, the demo password (`data/START_HERE.local.md`).
2. Click one of the ready-made questions, or type a question in the chat box. Your previous chats are listed on the left.
3. A line at the top says whether the LLM Guard is reachable. If it is not, **every chat question is refused** with
   "I cannot process this request due to enterprise security guidelines". That is the Guard being unreachable (the system
   refuses rather than skip the safety scan), not a judgement about your question. Fix: `connect_guard_only.bat` and
   `LLM_GUARD_TARGET=tunneled`, then restart the API (see above). Ready-made questions and history work without the Guard.

To point the page at another API: set `INFINITY_API_URL` (default `http://localhost:8090`).
