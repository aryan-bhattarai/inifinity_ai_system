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
