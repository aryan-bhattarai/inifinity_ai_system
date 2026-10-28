# Deployment and operations guide

## What runs where

| Part | Where | Notes |
|---|---|---|
| API (FastAPI, `app.api.main:app`) | GPU server, `~/infinity_ai_main` | started by `scripts/launch_main.sh` |
| LLM Guard (3 GPU replicas + load balancer, port 50050) | GPU server, `~/infinity_ai_guard` | started by its own `launch_replicas.sh` |
| Redis | GPU server (system service) | sessions, refresh tokens, chat memory, rate limits. Redis 6.2 or newer. |
| SQL Server | database server | data views, `control` schema, `dbo.conversation_turns` |

`scripts/launch_all.sh --start|--stop|--status` starts Redis, then the Guard cluster, then the API.

## Database logins (least privilege)

The API never connects as an administrator. Three logins, each with exactly what it needs:

| Login | Setting | May do |
|---|---|---|
| `infinity_app_reader` | `SQL_USER` / `SQL_PASSWORD` | SELECT on the `vw_*` views, the `DIM_*` tables the tools read and `dbo.conversation_turns` (history). DENY on schema `control`. No writes, no core-banking tables. |
| `infinity_control_reader` | `CONTROL_SQL_USER` / `CONTROL_SQL_PASSWORD` | SELECT on schema `control` only (clients, users, branch rights). |
| audit writer | `SQL_AUDIT_USER` / `SQL_AUDIT_PASSWORD` | INSERT on `dbo.conversation_turns` only. |

Create the first two with `python -m scripts.create_app_login` and `python -m scripts.provision_demo`
(an administrator login is typed at a prompt or given as `SQL_ADMIN_USER` / `SQL_ADMIN_PASSWORD`; keep
those out of the server's `.env`). In production the service **refuses to start** if `SQL_USER` is `sa`.

## Production settings (`APP_ENV=production`)

With `APP_ENV=production` the API checks its configuration at start-up and refuses to run, listing every
problem at once (`app/startup_checks.py`, plus the JWT key and Redis checks):

| Setting | Required value |
|---|---|
| `JWT_SIGNING_KEY` | random secret of 32+ characters, the same on every worker and server instance |
| `REDIS_URL` | contains a password (`redis://:password@host:6379/0`; `rediss://` for TLS) |
| `CORS_ALLOWED_ORIGINS` | the real frontend origins, comma separated; never `*` or empty |
| `LLM_GUARD_FAIL_OPEN` | `false` (chat is refused while the guard is unreachable) |
| `SQL_USER` | a least-privilege login, not `sa` |
| `CONTROL_SQL_DB`, `CONTROL_SQL_USER`, `CONTROL_SQL_PASSWORD` | set (`CONTROL_SQL_SERVER` empty = same server as `SQL_SERVER`) |
| `DATA_SOURCE_CLIENT_IDS` | the client ids served by this data source |
| `CONVERSATION_LOG_ENABLED`, `SQL_AUDIT_USER`, `SQL_AUDIT_PASSWORD` | audit log on, with its write-only login |
| `ENABLE_API_DOCS` | unset or `false` (the interactive docs and schema are not served) |
| `API_WORKERS` | 1 or more; 2-4 is typical (workers share Redis, so limits and sessions stay consistent) |
| `RATE_LIMIT` | `<count>/<second\|minute\|hour>`, per user, chat routes only (default `20/minute`) |

## Starting, stopping, checking

```
~/infinity_ai_main/launch_main.sh --start      # API only (reads API_PORT and API_WORKERS from .env)
~/infinity_ai_main/launch_main.sh --status
~/infinity_ai_main/launch_main.sh --stop
curl -s localhost:8090/healthz                 # liveness: {"status":"ok"}
curl -s localhost:8090/readyz                  # readiness: redis, control_db, data_db, llm_guard
tail -f ~/infinity_ai_main/api.log
```

`/readyz` returns 503 if Redis, the control database or the data database is down. `llm_guard: down`
with `chat_available: false` means login, history and quick questions work but chat questions are
refused. Every response carries `X-Request-ID`; quote it when reporting a problem and grep it in the log.

## Managing clients and users

The API only reads the control database. Users are recorded by an operator (or an onboarding job that
calls the same functions) with `python -m scripts.manage_control_db`:

```
python -m scripts.manage_control_db add-client himal-bank "Himal Bank"
python -m scripts.manage_control_db add-user --client himal-bank --user-id 0201 --username sita \
    --full-name "Sita Sharma" --role BRANCH_MANAGER --branches 014,022
python -m scripts.manage_control_db add-user --client himal-bank --user-id 0001 --username head \
    --full-name "Head Office" --role HEAD_OFFICE --all-branches
python -m scripts.manage_control_db set-user-active --client himal-bank --username sita --inactive
python -m scripts.manage_control_db grant-branch --client himal-bank --username sita 031
python -m scripts.manage_control_db list-users --client himal-bank
```

There is deliberately no self-registration. Changes apply to new logins immediately and to existing
sessions at their next token renewal (at most 15 minutes).

## Looking at the data yourself

`database/control/inspect_control.sql` is a set of read-only queries (clients, users, scopes, branch
rights, conversation rows per client, and what each application login may do).

## Rotating secrets

- **JWT signing key**: change `JWT_SIGNING_KEY` and restart every instance together. All sessions end
  and users log in again.
- **A SQL login password**: `ALTER LOGIN ... WITH PASSWORD`, update `.env`, restart.
- **A user's password**: `set-password` above.

## Not covered yet (be aware before calling this "done")

- **TLS** is not terminated by this service. Put it behind a reverse proxy or load balancer with a
  certificate, or start uvicorn with certificate options. Until then tokens travel unencrypted on the LAN.
- **Per-client data isolation inside the database** (a `tenant_id` column with row-level security) and
  separate data sources per client are not built. Today every served client reads the same database
  through branch filters in the application.
- **Load**: the request path makes 3 or more sequential LLM calls plus the guard scan per chat question.
  No load test at the target of 500+ clients has been run, and there are no caches yet.
- **Monitoring**: logs are structured text on disk; there are no metrics, alerts or tracing export.
- **Backups, high availability and Redis persistence** are infrastructure and are not configured here.
- **The refresh-token store** and rate limiter need Redis. If Redis is down, login and renewal return 503.
- **The Streamlit demo** reads core-banking user tables and does not work with the least-privilege login.

## Deploying to the GPU server

From your laptop, in the project root, with everything committed:

```
scripts/deploy_to_gpu_server.sh
```

It exports the committed code (`git archive`), uploads it, verifies the checksum, backs up the current
deployment (`~/infinity_ai_main_backup_<time>.tgz` and `.env.bak_<time>`), stops the API, replaces the code,
checks that every file compiles with the server's Python, and starts the stack with `launch_all.sh --start`.
Redis and the Guard cluster are never restarted by it. `.env`, `.venv`, certificates and logs are kept.
To undo a deployment: `tar xzf ~/infinity_ai_main_backup_<time>.tgz -C ~`, restore `.env.bak_<time>` if the
settings changed, then `~/infinity_ai_main/launch_all.sh --start`.

The server cannot reach SQL Server (or GitLab) by itself. The database is reached through the bridge your
laptop opens: run `connect_gpu_server.bat` and keep it open (it forwards the API to http://localhost:8090,
the Guard to localhost:50050, and gives the server a route to the database on its port 1433). Without it
`/readyz` says `control_db` and `data_db` are `unavailable` and login answers 503.

`launch_all.sh --start` is idempotent. The Guard's own `launch_replicas.sh` is not (running it twice starts
duplicate load balancers on port 50050); stop the cluster with `launch_replicas.sh --stop` before starting it.

## Verifying a deployment

1. Open the bridge on your laptop and leave the window open: `connect_gpu_server.bat`.
2. From your laptop (through the bridge, API at `localhost:8090`):

   ```
   curl -s localhost:8090/healthz                      # {"status":"ok"}
   curl -s localhost:8090/readyz                       # all checks "ok", llm_guard "up", chat_available true
   python -m scripts.demo_smoke_test --base-url http://localhost:8090 --chat --rate-limit
   ```

   The smoke test logs in as the demo users and checks login, scopes, token rejection, quick questions,
   history, refresh/replay/logout, health and headers, one real chat answer and the rate limit.
3. On the server (`ssh aryan.bhattarai@infodevelopers.local@192.168.10.121`):

   ```
   ~/infinity_ai_main/launch_all.sh --status           # ports and GPU
   tail -f ~/infinity_ai_main/api.log                  # one line per request, with its X-Request-ID
   curl -s localhost:8090/readyz
   ~/infinity_ai_main/launch_main.sh --stop            # stop only the API
   ~/infinity_ai_main/launch_all.sh --start            # start everything that is not already running
   ```

## What `--stop` and `--status` do

`~/infinity_ai_main/launch_all.sh` controls the whole stack:

| Command | Result |
|---|---|
| `--start` | starts what is not running: Redis (checked), the Guard cluster, the API. Safe to run any time. |
| `--stop` | stops the API, then the Guard cluster (every guard process of its folder, tracked or not), then prints the status. |
| `--restart` | `--stop`, then `--start`; it does not start if the stop was incomplete. |
| `--status` | one summary: Redis, Guard cluster (load balancer + each replica, flags duplicates), API. `--status --ports` adds the raw listening ports. |

After `--stop` the status shows the API and the Guard as stopped. **Redis still shows as running, on purpose**: it
is a shared system service that starts at boot, is password-protected, and stopping it needs root (which the
launcher does not have and should not use). Every other component must show stopped.

The Guard launcher (`~/infinity_ai_guard/scripts/launch_replicas.sh`, source in `scripts/launch_replicas.sh`)
used to track only the PIDs in its files; a second start overwrote them, so `--stop` missed the real replicas
and left several load balancers on port 50050. It now finds its processes by what they are (only those of
its own folder), refuses to start twice, waits for the replicas to be ready, and `--stop` kills everything and
checks the ports. The deploy script installs it and keeps the previous one as `launch_replicas.sh.bak_<time>`.
Self-tests: `scripts/deploy/verify_launcher.sh` and `scripts/deploy/verify_guard_launcher.sh` (they use fakes on
throwaway ports and cannot touch the real services).

## Seeing the API docs from another laptop

In production the interactive `/docs` page is **off** (and the production start-up check forbids turning it on):
it would list every route to anyone who can reach the server. Port 8090 is also not reachable from the office
network directly, only SSH (port 22) is. So:

- **Read the reference (no server needed):** open `docs/api_reference.html` from the repository in any browser. It
  is generated from the application code (`python -m scripts.export_openapi`, which also refreshes `openapi.json`),
  so it always matches the code. Import `openapi.json` into Postman or Insomnia to call the API.
- **Call the live API from another laptop:** open a tunnel that forwards only the API port, then use curl, Postman
  or the smoke test against `http://localhost:8090`:

  ```
  ssh -N -L 8090:localhost:8090 aryan.bhattarai@infodevelopers.local@192.168.10.121
  python -m scripts.demo_smoke_test --base-url http://localhost:8090
  ```

  Do **not** add `-R 1433:...` on a second laptop: the database route can be held by one bridge at a time
  (`connect_gpu_server.bat`), and a second one fails with "remote port forwarding failed".
- **A live Swagger page, for a demo only:** set `APP_ENV=staging` and `ENABLE_API_DOCS=true` in the server's `.env`
  and restart. `staging` switches the production safety checks off (wildcard CORS, fail-open guard and similar are
  then allowed), so use it only with demo data and switch back to `production` afterwards. Then
  `http://localhost:8090/docs` works through the tunnel.

## Sharing the API with other people

**Why other laptops cannot reach it today:** the server's own firewall (`ufw`) is active and the office network
only gets SSH (port 22); ports 80, 443, 8080, 8443 and 8090 give no answer. Opening a port needs root on the
server, so it is an administrator's change. Also, the server cannot reach SQL Server by itself, so the API
currently depends on one person keeping `connect_gpu_server.bat` (the `-R 1433` route) open.

| Option | Who can use it | What it needs |
|---|---|---|
| **A. Firewall change (the real fix)** | everyone on the office network, including the backend team | An administrator opens TCP 443 (with nginx and TLS, `deploy/nginx/infinity-api.conf`) or at least 8090 from the office subnets, and allows the server to reach SQL Server on 1433. The ready-to-send request is `docs/network_access_request.md`. |
| **B. SSH tunnel per person (works today)** | colleagues who can already log in to the server by SSH | They run `connect_api_only.bat their.name@infodevelopers.local` (or `scripts/connect_api_only.sh`) and use `http://localhost:8090`. API only; the database route stays with `connect_gpu_server.bat`. |
| **C. Run it for them** | people without server access | Share your screen, or send them `docs/api_reference.html` and `openapi.json` (the offline reference), or have them run the API locally with `run_api.bat`. |

Not recommended: a public tunnelling service or opening the port to the internet. The API serves banking data and
should be reachable from the office network only. Plain HTTP on the LAN sends access tokens unencrypted; use
option A with TLS before real client data is involved.

For option A the API trusts the client address from a proxy on the same machine (`--proxy-headers`, trusted only
from 127.0.0.1), which `launch_main.sh` now enables; it takes effect at the next deploy.
