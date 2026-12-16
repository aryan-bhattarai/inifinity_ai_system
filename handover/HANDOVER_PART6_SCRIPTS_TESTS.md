# Handover Part 6: Operational scripts, deployment, load testing and the test suite

> **Part 6 of the INFINITY AI handover.** Start with [HANDOVER.md](HANDOVER.md) for the overview, the feature map
> and the list of risks. Line numbers refer to git commit `9c987d9` (2026-12-08); if the code has changed since,
> search for the function or class name shown next to the line number.

All paths are relative to the repository root. Line numbers were taken from the files as they are at commit `9c987d9` (branch `main`). No passwords, tokens or keys are copied here.

---

## 1. Plain-language overview

The `scripts/` folder holds everything that is **not** part of the running API but is needed to build, run, operate, check or measure it. The `tests/` folder holds the automated unit and integration tests (pytest). Only `tests/` is collected by pytest (`pyproject.toml:25-27`, `testpaths = ["tests"]`). The `scripts/test_*.py` files are manual probes, **not** tests.

There are six kinds of scripts:

| Kind | Scripts | Who runs it | Where |
|---|---|---|---|
| **Deployment** | `deploy_to_gpu_server.sh`, `deploy/remote_deploy.sh` | Developer / release engineer | Started on the laptop (Git Bash, WSL or Linux); `remote_deploy.sh` is streamed over SSH and runs on the GPU server |
| **Launchers (process control)** | `launch_all.sh`, `launch_main.sh`, `launch_replicas.sh`, `run_api.sh`, `run_streamlit.sh`, `load_balancer.py` | Operator | GPU server (Linux). On the server they are copied to `~/infinity_ai_main/` (API) and `~/infinity_ai_guard/scripts/` (Guard) |
| **Launcher self-tests** | `deploy/verify_launcher.sh`, `deploy/verify_guard_launcher.sh` | Operator after changing a launcher | Any Linux box, safe on the live server (throwaway ports, temp folders) |
| **Operator / database admin tools** | `admin_db.py` (shared helper), `manage_control_db.py`, `create_app_login.py`, `provision_demo.py`, `hash_password.py`, `apply_metrics.py`, `run_all_aggregations.py`, `export_openapi.py` | DBA / operator | Laptop or server, wherever there is a `.env` and network access to SQL Server. Most need an **administrator** SQL login |
| **Evaluation / demo / smoke** | `run_query_catalogue.py`, `run_50_questions_trace.py`, `generate_golden_all_50.sql`, `test_golden.py`, `demo_smoke_test.py`, `demo_api_client.py` (library for the Streamlit demo), `test_complete_pipeline.py`, `test_quick.py`, `test_sec.py`, `debug_stream.py`, `connect_api_only.sh` | Developer / QA | Laptop, talking to the live API / DB / Guard through SSH tunnels |
| **Load testing** | `load/k6_guard_load_test.js`, `load/run_benchmarks.py`, `load/payloads.json` + result JSON files | Performance engineer | Machine with `k6` that can reach the Guard gRPC port |

Rule of thumb: anything that **writes** to SQL Server (`manage_control_db.py`, `create_app_login.py`, `provision_demo.py`, `apply_metrics.py --apply/--recompute`, `run_all_aggregations.py`) needs care and, except `run_all_aggregations.py`, an administrator login from `SQL_ADMIN_USER` / `SQL_ADMIN_PASSWORD` or a prompt (`scripts/admin_db.py:38-50`).

Related files outside this scope that the scripts reference: Windows tunnel batch files at the repo root (`connect_gpu_server.bat`, `connect_guard_only.bat`, `connect_api_only.bat`, `run_api.bat`, `run_streamlit.bat`, `stop_api.bat`), the nginx config `deploy/nginx/infinity-api.conf`, `docs/deployment.md`, `docs/demo.md`, `docs/auth_and_tenancy.md`, and `streamlit_app.py`.

---

## 2. Deployment and runtime topology (as implemented by the scripts)

### 2.1 Machines, folders, ports

| Item | Value | Source |
|---|---|---|
| GPU server address | `192.168.10.121` (domain logins `name@infodevelopers.local`) | `scripts/deploy_to_gpu_server.sh:21`, `scripts/connect_api_only.sh:16` |
| Default deploy SSH target | `aryan.bhattarai@infodevelopers.local@192.168.10.121` (override with `DEPLOY_SERVER`) | `scripts/deploy_to_gpu_server.sh:21` |
| API folder on server | `~/infinity_ai_main` (has `.env`, `.venv`, `api.log`, `.main_pids`, `.main_port`) | `scripts/deploy/remote_deploy.sh:21`, `scripts/launch_main.sh:22-24` |
| Guard folder on server | `~/infinity_ai_guard` (separate checkout of the LLM Guard project; has `.env.guard`, `.venv`, `server.key`/`server.crt`, `logs/`, `logs/pids/`) | `scripts/launch_all.sh:10`, `scripts/launch_replicas.sh:29-34,58-60` |
| FastAPI (uvicorn) | port `8090` by default (CLI arg, `$PORT`, `API_PORT` in `.env`), bound `0.0.0.0`, workers = `API_WORKERS` (default 1) | `scripts/launch_main.sh:28-49,118-125` |
| Reverse proxy | nginx on the same machine (`deploy/nginx`); uvicorn trusts `X-Forwarded-*` only from `127.0.0.1` | `scripts/launch_main.sh:17-18,124` |
| Redis | system service `redis-server` (systemd), URL and password from `REDIS_URL` in `~/infinity_ai_main/.env`; port 6379 | `scripts/launch_all.sh:18-48,163` |
| LLM Guard replicas | 3 plaintext gRPC servers on `127.0.0.1:50051-50053` (`GUARD_REPLICAS`, `GUARD_BASE_PORT`), 4 gRPC workers each, `--use-gpu --cuda-device 0` with `--gpu` | `scripts/launch_replicas.sh:36-45,213-232` |
| Guard load balancer | TLS gRPC on port `50050` (`GUARD_LB_PORT`), round-robin to the replicas | `scripts/launch_replicas.sh:241-249`, `scripts/load_balancer.py:48-53,114-130` |
| Streamlit demo | port `8501`, log `streamlit.log`, talks to `INFINITY_API_URL` (default `http://localhost:8090`) | `scripts/run_streamlit.sh:2-12,29` |
| GPU | RTX 2080 (per launcher message) | `scripts/launch_all.sh:63` |
| SQL Server | NOT on the GPU server. The server reaches it through a reverse SSH tunnel (`-R 1433`) opened from a laptop with `connect_gpu_server.bat`; only one such bridge may hold the port at a time | `scripts/deploy_to_gpu_server.sh:16-17`, `scripts/connect_api_only.sh:8-9` |

### 2.2 How processes are kept alive

- There is **no systemd unit** for the API or the Guard. Both are started with `setsid nohup ... &` so that closing SSH cannot kill them (`scripts/launch_main.sh:121-125`, `scripts/launch_replicas.sh:220-228,245`). They **do not survive a reboot** (`scripts/launch_main.sh:10-11`). After a reboot, run `~/infinity_ai_main/launch_all.sh --start`.
- Redis is the only systemd service; `launch_all.sh` tries `sudo -n systemctl start redis-server` if it does not answer (`scripts/launch_all.sh:35-36`), and `--stop` deliberately leaves Redis running (`scripts/launch_all.sh:130`).
- Process tracking: API PID in `.main_pids` (the PID is a process-group leader; stop signals the whole group, `scripts/launch_main.sh:155-163`). Guard PIDs in `logs/pids/*.pid`, but the Guard launcher also finds processes by command line + working directory, so lost PID files never leave orphans (`scripts/launch_replicas.sh:65-72,113-147`).

### 2.3 Tunnels (laptop side)

- `scripts/connect_api_only.sh:16` forwards only the API: `ssh -N -L 8090:localhost:8090 <login>@192.168.10.121`. After that the API is `http://localhost:8090` on the laptop.
- The Windows `.bat` files at the repo root do the same for the Guard (`connect_guard_only.bat`) and for the database bridge (`connect_gpu_server.bat`). They are outside this part's scope.

### 2.4 How code gets to the server: step-by-step deploy

`scripts/deploy_to_gpu_server.sh` (laptop) + `scripts/deploy/remote_deploy.sh` (server):

1. **Refuse a dirty tree.** Any staged or unstaged change stops the deploy (`scripts/deploy_to_gpu_server.sh:25-28`). Only committed code is shipped.
2. **Build the release archive** with `git archive --format=tar.gz <ref>` (default `HEAD`, or a tag/branch/commit as `$1`) into a temp folder (`:22,30-33`). Because it is `git archive`, `.env`, credentials and untracked files can never be included (`:12-13`).
3. **Upload** with `scp -o BatchMode=yes` to `~/infinity_ai_release_<timestamp>.tgz` (`:35`) and **compare SHA-256** prefixes locally vs remotely (`:36-38`).
4. **Run `remote_deploy.sh` on the server** by piping it into `ssh ... "bash -s -- <ts>"` (`:40`). On the server it:
   1. Backs up `~/infinity_ai_main` (without `.venv` and `*.log`) to `~/infinity_ai_main_backup_<ts>.tgz` and copies `.env` to `.env.bak_<ts>` (`scripts/deploy/remote_deploy.sh:27-34`). Optional args 2 and 3 skip the backup / name an existing one (`:13,19-20`).
   2. Stops the API with `./launch_main.sh --stop` and waits up to 40 s for port 8090 to free; fails if still busy (`:36-43`).
   3. Deletes `app scripts tests database docs proto` and untars the release over the folder (`:45-47`). Copies `launch_main.sh launch_all.sh run_api.sh run_streamlit.sh` from `scripts/` to the folder root and makes them executable (`:48`).
   4. If `~/infinity_ai_guard/scripts/launch_replicas.sh` differs from the release copy, backs it up as `.bak_<ts>` and installs the new one (`:51-56`). It does not restart the Guard.
   5. Compile check: `.venv/bin/python -m compileall -q app scripts tests streamlit_app.py` (`:58-60`).
   6. Syntax check of the four launchers with `bash -n` (`:62-63`).
5. **Start** with `ssh ... "cd ~/infinity_ai_main && ./launch_all.sh --start"` unless `DEPLOY_NO_START=1` (`scripts/deploy_to_gpu_server.sh:42-44`). `launch_all.sh` is idempotent: Redis and a Guard cluster already answering on 50050 are left untouched (`scripts/launch_all.sh:31-34,65-67`).
6. **Verify**: `ssh <server> 'curl -s localhost:8090/readyz'` (`scripts/deploy_to_gpu_server.sh:45`).

**Rollback** (`scripts/deploy/remote_deploy.sh:15`): `tar xzf ~/infinity_ai_main_backup_<ts>.tgz -C ~ && cp ~/infinity_ai_main/.env.bak_<ts> ~/infinity_ai_main/.env`, then `~/infinity_ai_main/launch_all.sh --start`.

Not done by the deploy (by design, `scripts/deploy_to_gpu_server.sh:16-17`): editing the server `.env`, installing new Python packages into `.venv`, opening the database bridge, running SQL migrations.

### 2.5 Start order (launch_all.sh --start)

`scripts/launch_all.sh:50-109`: (1) Redis ping via `redis-cli` using `REDIS_URL` (password passed through `REDISCLI_AUTH`, never on the command line), start it if needed, 10 s budget; (2) Guard cluster: skip if 50050 answers, else `~/infinity_ai_guard/scripts/launch_replicas.sh --gpu`, then wait up to 15 s for 50050 (only a warning if it does not open); (3) API with `~/infinity_ai_main/launch_main.sh --start [PORT]`; exit 1 on failure; (4) print `status_all`. Stop order is the reverse (API, then Guard) (`:111-140`).

---

## 3. Scripts, file by file

### `scripts/deploy_to_gpu_server.sh` (45 lines)
**Purpose:** Deploy committed code from the laptop to the GPU server and restart the API.
**How to run:** from the repo root in Git Bash / WSL / Linux: `scripts/deploy_to_gpu_server.sh [ref]`. Env: `DEPLOY_SERVER` (SSH target, default at line 21), `DEPLOY_NO_START=1` (replace code only). Needs key-based SSH (BatchMode, no password prompt) and a clean working tree.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-18 | Header | Usage, what it does, what it does not do |
| 19 | `set -euo pipefail` | Stop on any error |
| 21-23 | Settings | `SERVER`, `REF`, `cd` to repo top |
| 25-28 | Clean-tree check | Exit 1 if staged/unstaged changes |
| 30-33 | Archive | `git archive` of `REF` to a temp `.tgz`, print short hash and size |
| 35-38 | Upload + checksum | `scp`, compare first 16 hex chars of `sha256sum` |
| 40 | Remote deploy | Pipe `scripts/deploy/remote_deploy.sh` into `ssh bash -s -- <ts>` |
| 42-44 | Start | `launch_all.sh --start` on the server unless `DEPLOY_NO_START=1` |
| 45 | Hint | How to check `/readyz` |

**Danger notes:** Restarts production API (short downtime). Does not touch DB, `.env`, Redis or a running Guard. Default `SERVER` is the original developer's account: successors must set `DEPLOY_SERVER`.

### `scripts/deploy/remote_deploy.sh` (64 lines)
**Purpose:** Runs on the server; backs up, stops API, replaces code, checks it compiles.
**How to run:** never by hand from the laptop; it is streamed by `deploy_to_gpu_server.sh`. Manual form on the server: `bash -s -- <ts> [skip_backup 0|1] [backup_ts] < remote_deploy.sh` with `~/infinity_ai_release_<ts>.tgz` already uploaded (`:13-14`).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-16 | Header | Steps, usage, rollback command (`:15`) |
| 17-25 | Setup | `set -u`; paths `MAIN`, `REL`, `BACKUP`; exit if archive missing |
| 27-34 | [1/5] Backup | tar of `infinity_ai_main` minus `.venv` and `*.log`; `.env.bak_<ts>` |
| 36-43 | [2/5] Stop | `./launch_main.sh --stop`; wait up to 40 s for port 8090 to close (hard-coded 8090) |
| 45-49 | [3/5] Replace | `rm -rf app scripts tests database docs proto`; untar; copy 4 launchers to root |
| 51-56 | Guard launcher | Install new `launch_replicas.sh` into `~/infinity_ai_guard/scripts/` if changed (backup kept) |
| 58-60 | [4/5] Compile | `compileall` over `app scripts tests streamlit_app.py` |
| 62-64 | [5/5] Launcher syntax | `bash -n` each launcher; print start hint |

**Danger notes:** Deletes `docs/` on the server, so any server-only file there (for example a `docs/demo_accounts.local.md` created on the server) is lost; it survives only in the backup tarball. Files in folders it does not delete (for example `config/`, repo root) are overwritten but files removed from git there are **not** removed from the server. Uses `set -u` without `-e`: each step checks for itself.

### `scripts/deploy/verify_launcher.sh` (109 lines)
**Purpose:** Self-test of `launch_main.sh` using a fake `uvicorn` on port 18090 in a temp folder.
**How to run:** `scripts/deploy/verify_launcher.sh` on Linux (needs `python3`, `curl`, `ps`). Env: `TEST_PORT` (default 18090). Exit 0 only if all checks pass.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-12 | Header | What is checked |
| 13-24 | Setup + `cleanup` | Temp dir; kill leftover process group and busy-port helper on exit |
| 26-32 | Helpers | `check`, `port_open`, `port_closed`, `pid_alive` |
| 34-62 | Sandbox | Copy launcher; fake `.venv/bin/activate`; `.env` with `API_PORT`; fake uvicorn in Python with modes `normal`/`die`/`slow` |
| 64-72 | 1. start/stop | Start, `/healthz`, alive, `--status`, own session (`setsid`), no TTY |
| 73-75 | 2. twice | Second start refused, first still serving |
| 76-81 | 3. stop | Port free, no stale PID file, status exit code 3 |
| 83-88 | 4. busy port | Start refused with "already in use" |
| 90-94 | 5. dies at start | Failure reported, log shown, no stale PID |
| 96-106 | 6. slow shutdown | Stop waits >= 3 s, immediate restart works |
| 108-109 | Result | Summary and exit code |

**Danger notes:** Safe; never touches the real API.

### `scripts/deploy/verify_guard_launcher.sh` (116 lines)
**Purpose:** Self-test of `launch_replicas.sh` with fake `guard.server` / `guard.load_balancer` modules on ports 18150-18152 (+18199 "foreign").
**How to run:** `scripts/deploy/verify_guard_launcher.sh` on Linux (uses `/proc`, `pgrep`, `setsid`). Safe on the live GPU server.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-13 | Header | Scope of checks |
| 14-32 | Setup | Temp dirs `T` and `OTHER`; ports; `cleanup`; helpers; `procs` counts guard processes whose cwd is `T` |
| 34-63 | Sandbox | Launcher copy, symlinked python, `.env.guard` (2 replicas), fake server (modes normal/crash/slow), fake LB with `SO_REUSEPORT` |
| 65-68 | 0. foreign process | Starts a guard process in another folder (stands in for the real cluster) |
| 70-77 | 1. start/status | 3 processes, ports open, status exit 0, PID files, own session |
| 79-82 | 2. second start | Refused, says "already running", no extra processes |
| 84-94 | 3. lost tracking | Bad PID files + duplicate LB; status not complete; stop kills all 4; foreign untouched |
| 96-99 | 4. nothing running | Stop OK, status STOPPED exit 1 |
| 101-105 | 5. crash at start | Fails, shows "CUDA out of memory", nothing left |
| 107-113 | 6. slow shutdown | Stop waits, foreign process still untouched |
| 115-116 | Result | Summary/exit code |

**Danger notes:** Safe. Proves the launcher only touches processes started from its own folder.

### `scripts/connect_api_only.sh` (16 lines)
**Purpose:** SSH tunnel for one person: laptop `localhost:8090` -> server API.
**How to run:** `scripts/connect_api_only.sh your.name@infodevelopers.local` (prompts if omitted). Keep running; Ctrl+C disconnects.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-10 | Header | Usage; warns not to add `-R 1433` (DB bridge) |
| 11-14 | Login | From `$1` or prompt |
| 15-16 | Tunnel | `exec ssh -N -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes -L 8090:localhost:8090 <login>@192.168.10.121` |

**Danger notes:** None; read-only network forward.

### `scripts/launch_all.sh` (196 lines)
**Purpose:** Master launcher on the GPU server: Redis -> Guard cluster -> API; stop; restart; status.
**How to run (on server):** `~/infinity_ai_main/launch_all.sh --start [PORT] | --stop | --restart [PORT] | --status [--ports]`. Reads `REDIS_URL` from `~/infinity_ai_main/.env`.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-11 | Header, paths | `GUARD_DIR=$HOME/infinity_ai_guard`, `MAIN_DIR=$HOME/infinity_ai_main` |
| 13-16 | `port_open` | Bash `/dev/tcp` check on 127.0.0.1 |
| 18-28 | `redis_url`, `redis_alive` | Parse `REDIS_URL`; `redis-cli ping` with `REDISCLI_AUTH` |
| 30-48 | `ensure_redis` | Start `redis-server` via systemctl if needed; 10 s wait |
| 50-109 | `start_all` | Step 1 Redis; Step 2 Guard (skip if 50050 open, else `launch_replicas.sh --gpu`, wait 15 s); Step 3 `launch_main.sh --start` |
| 111-140 | `stop_all` | Stop API then Guard; Redis left running; returns non-zero if a stop failed |
| 142-170 | `status_all` | Redis state, Guard `--status`, API `--status`, optional `ss -tlpn` port list, `nvidia-smi` VRAM |
| 172-196 | `case` | Dispatch `--start/--stop/--restart/--status`, usage |

**Danger notes:** Controls production processes. `--restart` refuses to start if the stop was incomplete (`:179-183`). The comment at `:64` ("launch_replicas.sh does not check for running replicas") is outdated: `launch_replicas.sh:157-165` now refuses a second start; the port check is still a useful extra guard.

### `scripts/launch_main.sh` (222 lines)
**Purpose:** Start/stop/status of the FastAPI backend only.
**How to run (on server):** `~/infinity_ai_main/launch_main.sh --start [PORT] | --stop | --status`. Env/`.env`: `PORT`, `API_PORT`, `API_WORKERS`, `STOP_TIMEOUT` (default 40).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-21 | Header | Behaviour contract (setsid, refusal rules, proxy headers) |
| 22-26 | Constants | PID/port files, `STOP_TIMEOUT=40`, `GRACEFUL_SHUTDOWN_SECONDS=10` |
| 28-49 | `get_configured_port` | Arg > `$PORT` > `API_PORT` in `.env` > 8090 |
| 51-58 | `get_env_value` | Read a key from `.env` |
| 60-62 | `port_in_use` | `/dev/tcp` probe |
| 64-73 | `wait_for_exit` | Poll `kill -0` up to N seconds |
| 75-95 | `wait_until_ready` | Poll `/healthz` up to 60 s; fail fast if process dies; print `/readyz` |
| 97-145 | `start_services` | Refuse if PID alive or port busy; `setsid nohup uvicorn app.api.main:app --host 0.0.0.0 --workers N --timeout-graceful-shutdown 10 --proxy-headers --forwarded-allow-ips 127.0.0.1 > api.log`; check alive after 2 s; readiness |
| 147-184 | `stop_services` | TERM the process group, wait, KILL after timeout; without PID file `pkill -f "uvicorn app.api.main:app"`; wait up to 15 s for port |
| 186-201 | `status_services` | Exit 0 running, 3 stopped, 2 port taken by something else |
| 203-222 | `case` | Dispatch and usage |

**Danger notes:** `--stop` without a PID file runs `pkill -f "uvicorn app.api.main:app"` (`:169-170`), which kills every matching uvicorn of the user (including one from another folder). `api.log` is overwritten at each start (`:125`).

### `scripts/launch_replicas.sh` (256 lines)
**Purpose:** Start/stop/status of the LLM Guard replicas and their load balancer. The authoritative copy lives in the Guard checkout (`~/infinity_ai_guard/scripts/`); `remote_deploy.sh` installs this repo's version there.
**How to run (on server, in the Guard folder):** `./scripts/launch_replicas.sh --gpu | --cpu | --stop | --status`. Config from `.env.guard`: `GUARD_REPLICAS` (3), `GUARD_BASE_PORT` (50051), `GUARD_LB_PORT` (50050), `GUARD_GRPC_WORKERS` (4), `GUARD_USE_GPU`, `GUARD_CUDA_DEVICE` (0), `GUARD_ONNX_INTRA_OP_THREADS` (4), `GUARD_ONNX_INTER_OP_THREADS` (2), `GUARD_START_TIMEOUT` (240), `GUARD_STOP_TIMEOUT` (30).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-21 | Header | Design reasons (process discovery, refusal, waits, setsid) |
| 23-45 | Setup | `set -euo pipefail`; `cd` project root; source `.env.guard`; defaults |
| 47-56 | Args | `--gpu`, `--cpu`, `--stop`, `--status` |
| 58-61 | Dirs | `logs/`, `logs/pids/`, owner UID |
| 63-80 | Helpers | `port_open`; `guard_pids` (pgrep `-m guard.(server|load_balancer)` + cwd == this folder); `all_ports`; `describe_pid` |
| 82-108 | STATUS | LB count (must be 1), each replica port, process count == replicas+1; exit 0 only if complete |
| 110-152 | STOP | `stop_everything`: union of PID files and discovered PIDs; TERM, wait, KILL; remove PID files; fail if a port stays busy |
| 154-165 | Start refusal | Refuse if any guard process or port already in use |
| 167-176 | Python detection | `.venv/bin/python` else `python3` |
| 178-201 | Banner, `fail_and_cleanup` | Print config; on failure show log tail and stop everything |
| 203-211 | `wait_for_port` | Wait for port, fail if process died or timeout |
| 213-232 | Start replicas | `setsid nohup $PYTHON -m guard.server --port P --replica-id i --grpc-workers --onnx-* --plaintext [--use-gpu --cuda-device N]`, logs `logs/replica_i.log` |
| 234-239 | Wait replicas | Models load onto the GPU first (up to 240 s) |
| 241-249 | Start LB | `setsid nohup $PYTHON -m guard.load_balancer`, log `logs/load_balancer.log` |
| 251-256 | Done | "Clients should connect to port :50050 with TLS" |

**Danger notes:** Starting two sets of replicas runs the GPU out of memory and several load balancers can silently share port 50050 (gRPC uses `SO_REUSEPORT`) (`:15-16,162`). Always `--status` first, `--stop` before re-starting.

### `scripts/load_balancer.py` (138 lines)
**Purpose:** Round-robin TLS gRPC reverse proxy for the `AnalyticsGuard` service (source/copy of the Guard project's `guard.load_balancer` module).
**How to run:** on the Guard host, from the Guard folder (needs `server.key`, `server.crt`, a `generated` stub package next to it): `python scripts/load_balancer.py`. Normally started by `launch_replicas.sh` as `-m guard.load_balancer`, not by hand. Env: `GUARD_LB_PORT`, `GUARD_BASE_PORT`, `GUARD_REPLICAS`, `GUARD_GRPC_WORKERS` (default 10 here) from `.env.guard` / `.env`.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-30 | Docstring | Behaviour, dependencies, notes |
| 32-46 | Imports | Loads `.env.guard` then `.env` before importing the `generated` stubs |
| 48-53 | Settings | Ports, replicas, workers, upstream list |
| 56-67 | `LoadBalancerService.__init__` | Insecure channels + stubs to `127.0.0.1:<port>` |
| 69-74 | `_get_stub` | Thread-safe round robin |
| 76-88 | `ScanInput` | Forward with metadata, 15 s timeout, try next upstream; abort with last error |
| 90-102 | `ScanOutput` | Same as `ScanInput` |
| 104-111 | `Health` | Forward with 5 s timeout; on error returns `healthy=True, version="0.2.0-lb"` |
| 114-134 | `serve` | Read key/cert, TLS server on `[::]:LB_PORT`, wait; Ctrl+C stops with 3 s grace |
| 137-138 | Entry point | `serve()` |

**Danger notes:** `Health` reports healthy even when the chosen replica is down (`:110-111`), so a Guard health check through the LB can hide a dead replica. Do not start it by hand while the cluster runs (duplicate LB on 50050).

### `scripts/run_api.sh` (18 lines)
**Purpose:** Run uvicorn in the **foreground** (simple, for manual debugging on the server; copied to the folder root by the deploy).
**How to run:** `./run_api.sh [extra uvicorn args]`. Env: `PORT`/`API_PORT` (8090), `WORKERS`/`API_WORKERS` (1).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-4 | Setup | `cd` to script dir, activate `.venv` |
| 6-10 | Port | `PORT` > `API_PORT` in `.env` > 8090 |
| 12-16 | Workers | `WORKERS` > `API_WORKERS` > 1 |
| 18 | Run | `exec uvicorn app.api.main:app --host 0.0.0.0 --port --workers "$@"` |

**Danger notes:** No `setsid`, no PID file, no proxy-header options: do not use it for the normal service (use `launch_main.sh`). It will clash with a running API on the same port.

### `scripts/run_streamlit.sh` (38 lines)
**Purpose:** Start/stop the Streamlit demo in the background on port 8501.
**How to run:** `./run_streamlit.sh` / `./run_streamlit.sh --stop`. Env: `INFINITY_API_URL` (read by the app).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-12 | Header, constants | Port 8501, `streamlit.log`, process pattern, 4 s wait |
| 14-21 | `--stop` | `pkill -f "streamlit run streamlit_app.py"` |
| 23-26 | Already running | Exit 0 if found |
| 28-31 | Start | `nohup setsid streamlit run streamlit_app.py --server.port 8501 --server.address 0.0.0.0 --server.headless true` |
| 33-38 | Check | Report started or point to log |

**Danger notes:** Binds `0.0.0.0` (reachable from the LAN). Not started by `launch_all.sh`.

### `scripts/admin_db.py` (60 lines)
**Purpose:** Shared helper giving operator scripts an **administrator** SQLAlchemy engine (never used by the API).
**How to run:** imported only. Env: `SQL_ADMIN_USER`, `SQL_ADMIN_PASSWORD` (or hidden prompt if a terminal is attached); target from `SQL_SERVER`, `SQL_DB`, `SQL_DRIVER`.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-22 | Docstring | Why a separate admin login; server `.env` must not hold it |
| 34-35 | Constants | Env var names |
| 38-50 | `admin_credentials` | Env first; if missing and no TTY -> `sys.exit`; else prompt (password via `getpass`) |
| 53-60 | `admin_engine` | `build_connection_url(..., "UID=..;PWD=..")` + `create_engine` |

**Danger notes:** Gives full admin access to whatever DB `.env` points at. Passwords are never printed.

### `scripts/manage_control_db.py` (366 lines)
**Purpose:** Operator CLI for clients, users, passwords, active flags and branch rights in the `control` schema (the API only reads it).
**How to run:** `python -m scripts.manage_control_db <command> ...` from the repo root. Commands (`:9-19,261-307`): `list-clients`, `list-users --client C`, `add-client ID "Name"`, `add-user --client --user-id --username --full-name (--branches 014,022 | --all-branches)`, `set-password --client --username`, `set-user-active --client --username (--active|--inactive)`, `set-client-active --client (--active|--inactive)`, `set-all-branches --client --username (--on|--off)`, `grant-branch --client --username CODE`, `revoke-branch --client --username CODE`. Needs `SQL_ADMIN_*` or a terminal prompt. Passwords are typed twice at a hidden prompt.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-38 | Docstring | Usage examples, design (no self-registration), effect timing |
| 52-55 | Constants | `MIN_PASSWORD_LENGTH=10`; regexes for client id, branch code, user fields |
| 58-70 | `ManageError`, `_require`, `_require_one_row` | Validation helpers |
| 73-85 | `add_client` | Insert if not exists; returns False if it existed |
| 88-137 | `add_user` | Validate; client must exist; refuse duplicate user id/username; insert with scrypt hash; grant branches |
| 140-151 | `set_password` | Update hash; must hit exactly one row |
| 154-160 | `set_user_active` | Toggle `is_active` |
| 163-169 | `set_client_active` | Toggle client `is_active` |
| 172-180 | `set_all_branches` | Toggle head-office flag |
| 183-190 | `_user_id_of` | Username -> user id |
| 193-204 | `grant_branch` | Insert right if not exists |
| 207-216 | `revoke_branch` | Delete right |
| 219-251 | `list_clients`, `list_users` | Listings with user count / scope |
| 254-258 | `_ask_new_password` | Hidden prompt twice |
| 261-307 | `build_parser` | argparse grammar |
| 310-350 | `run` | Dispatch one command, return message |
| 353-366 | `main` | One transaction (`admin_engine().begin()`), print result, exit 1 on `ManageError` |

**Danger notes:** WRITES to the control DB (users/passwords). All values are bound parameters. Changes apply to new logins immediately and to existing sessions at the next token renewal (`:22-23`).

### `scripts/create_app_login.py` (177 lines)
**Purpose:** One-time per server: create least-privilege SQL logins `infinity_app_reader` (SELECT on listed views/tables, DENY on schema `control`) and `infinity_audit_writer` (INSERT only on `dbo.conversation_turns`), then update `.env`.
**How to run:** `python -m scripts.create_app_login [--env-file other/.env ...]`. Needs admin creds (`SQL_ADMIN_*` or prompt). Idempotent (`:32`).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-35 | Docstring | What it grants, env changes |
| 49-64 | Constants | Login names; `PASSWORD_BYTES=18`; `READ_OBJECTS` (5 `vw_*` views, `DIM_ACCOUNT_HEAD`, `DIM_DATE`, `DIM_BRANCH`, `dbo.conversation_turns`) |
| 67-79 | `ensure_login` | CREATE/ALTER LOGIN with password (CHECK_POLICY ON on create) and CREATE USER |
| 82-90 | `grant_audit_access` | GRANT INSERT, DENY SELECT/UPDATE/DELETE on the log table, DENY schema `control` |
| 93-103 | `grant_read_access` | GRANT SELECT on each existing object; report missing; DENY schema `control` |
| 106-122 | `read_env_value`, `set_env_values` | Read/replace `KEY=value` lines keeping line endings |
| 125-127 | `new_password` | Generated password (prefix + `secrets.token_urlsafe(18)` + suffix) |
| 130-173 | `main` | Decide which passwords to (re)set, run DDL in AUTOCOMMIT, print summary, update `.env` (and extra env files) |

**Danger notes:** Needs SQL **sysadmin/securityadmin**-level rights. WRITES logins, users, grants and rewrites `.env` (new passwords go there). If `SQL_ADMIN_USER` is empty it **moves the old `SQL_USER`/`SQL_PASSWORD` into `SQL_ADMIN_*` in `.env`** (`:166-168`); on the server that contradicts `scripts/admin_db.py:6-7` ("the server's must not"), so remove `SQL_ADMIN_*` from the server `.env` afterwards. The test `tests/test_operator_scripts.py:272-293` keeps `READ_OBJECTS` in step with what the app reads; if you add a new view to the app, add it here and rerun.

### `scripts/provision_demo.py` (256 lines)
**Purpose:** DEVELOPMENT ONLY. Apply the control schema and a conversation-log migration, create the `infinity_control_reader` login, seed client `demo` with the 46 legacy demo users, update `.env`, write `docs/demo_accounts.local.md`.
**How to run:** `python -m scripts.provision_demo` with `APP_ENV=development` (refuses otherwise, `:212-214`) and admin creds.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-39 | Docstring | Steps 1-4 |
| 56-70 | Constants | SQL files (`database/control/001_control_schema.sql`, `database/migration/4_conversation_log_client.sql`), `.env`, accounts file, demo client, reader login, password alphabet, `GO` splitter |
| 73-78 | `apply_sql_file` | Run a T-SQL file batch by batch |
| 81-83 | `random_password` | Readable random demo password (10 chars) |
| 86-107 | `ensure_reader_login` | Create/alter login + user; GRANT SELECT ON SCHEMA::control |
| 110-115 | `legacy_user_service` | `UserService` over the admin engine (reader cannot read legacy tables) |
| 118-174 | `seed` | Insert client `demo`; one user per legacy user (username = legacy id), `all_branches=1` if the user holds every branch; branch rights; never overwrites existing users |
| 177-187 | `update_env` | Rewrite `.env` keys in place |
| 190-206 | `write_accounts_file` | Write demo credentials table (git-ignored) |
| 209-252 | `main` | Run the four steps |

**Danger notes:** WRITES schema, logins and users to the DB in `.env`; rewrites `.env` (`CONTROL_SQL_DB`, `CONTROL_SQL_USER`, `CONTROL_SQL_PASSWORD`, `DATA_SOURCE_CLIENT_IDS`); writes a plaintext demo password to `docs/demo_accounts.local.md`. Never run against production.

### `scripts/hash_password.py` (45 lines)
**Purpose:** Print a scrypt hash for `control.app_user.password_hash` (for manual inserts). Local only.
**How to run:** `python -m scripts.hash_password` (hidden prompt twice).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-23 | Docstring | Purpose and exit codes |
| 31-41 | `main` | Prompt twice, reject mismatch/empty, print `ScryptPasswordHasher().hash()` |

**Danger notes:** None (no DB, no network). Prefer `manage_control_db.py set-password`.

### `scripts/apply_metrics.py` (322 lines)
**Purpose:** Make `DIM_METRIC_GROUP` / `MAP_METRIC_ACCOUNT` match `config/metrics.yaml`, and optionally recompute the stored figures.
**How to run:** `python -m scripts.apply_metrics` (dry run), `--apply`, `--apply --recompute`, `--apply --recompute --from-date YYYY-MM-DD` (`:9-12`). Admin creds required.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-33 | Docstring | Modes, backups, warnings |
| 58-62 | Constants | `BACKUP_DIR=data/metric_backups`, `MAX_LISTED_HEADS=12`, `FIGURE_TOLERANCE=0.01` |
| 68-124 | Readers | `read_heads`, `read_stored_metrics`, `read_stored_mapping`, `read_latest_balances` (latest date, all branches), `read_stored_figures` |
| 130-181 | Report | `money`, `head_list`, `describe_change`, `impact_lines` (before/after totals), `stale_figure_lines` (stored figures vs stored formulas) |
| 187-196 | `save_backup` | JSON backup of current definitions |
| 199-241 | `write_texts`, `write_mapping` | Insert/update metric texts; replace one metric's mapping rows |
| 244-256 | `apply_plan` | Write and re-read; raise if result differs (transaction rolls back) |
| 262-271 | `parse_args` | `--from-date` needs `--recompute` |
| 274-315 | `main` | Dry run report; `--apply` in one transaction after backup; `--recompute` via `refresh_dates` (one commit per date) |
| 318-322 | Entry | `MetricDefinitionError` -> "Not applied" |

**Danger notes:** `--apply` and `--recompute` WRITE to the live shared DB; run off-hours (`:16-18`). Removing/renaming a metric is refused (`:32`).

### `scripts/run_all_aggregations.py` (97 lines)
**Purpose:** Backfill all aggregation tables by running `sp_RefreshDailyMetrics`, `sp_RefreshRollingStats`, `sp_RefreshDailyRatios`, `sp_RefreshCAGR` for every date in `FACT_DAILY_BALANCE`. Also provides `fact_dates` / `refresh_dates` to `apply_metrics.py`.
**How to run:** `python -m scripts.run_all_aggregations`.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-23 | Docstring | Warnings |
| 32-39 | Constants | Procedure names; `METRIC_PROCEDURES` (no rolling stats); `PROGRESS_EVERY=10` |
| 42-52 | `fact_dates` | Distinct dates (ascending), optional lower bound |
| 55-65 | `refresh_dates` | `EXEC <proc> @target_date = :td` for each date, commit per date |
| 68-93 | `run_aggregations` | Uses `DatabaseService` engine; stops if fact table empty |
| 96-97 | Entry | |

**Danger notes:** WRITES to the live DB, can run long. It connects with the **application** login (`DatabaseService` uses `SQL_USER`, `app/services/database_service.py:63-64`), not the admin login. Once `create_app_login.py` has switched `SQL_USER` to the read-only `infinity_app_reader`, this script will most likely fail with a permission error. Use `apply_metrics.py --recompute` (admin engine) for metric/ratio/CAGR recomputes, or run this with admin credentials in `SQL_USER` temporarily on a laptop.

### `scripts/export_openapi.py` (105 lines)
**Purpose:** Write `openapi.json` and a self-contained `docs/api_reference.html` (Swagger UI from CDN, "Try it out" off), because `/docs` is disabled in production.
**How to run:** `python -m scripts.export_openapi` after any route/model change. No DB contact.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-30 | Docstring | Why and what |
| 36-40 | Constants | Output files, Swagger UI 5.17.14, bridge URL `http://localhost:8090` |
| 42-76 | `PAGE_TEMPLATE` | HTML page |
| 79-85 | `build_schema` | `app.openapi()` with server = bridge URL |
| 88-91 | `render_page` | Embed schema with `</` escaped |
| 94-101 | `main` | Write both files |

**Danger notes:** Overwrites `openapi.json` and `docs/api_reference.html` in the repo. Tested by `tests/test_export_openapi.py`.

### `scripts/demo_api_client.py` (231 lines)
**Purpose:** HTTP client library used by `streamlit_app.py`: login, bearer + `X-Client-Id` headers, one transparent renewal on 401, SSE parsing.
**How to run:** imported (not a CLI).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-21 | Docstring | Design notes |
| 30-35 | Constants | Base URL `http://localhost:8090`, timeouts 60/300/15 s |
| 38-56 | `ApiError`, `SessionExpiredError`, `StreamEvent` | Types |
| 59-83 | `parse_sse`, `_decode` | SSE lines -> events; JSON or `{"text": ...}` |
| 86-101 | `_detail_of` | Readable error, joins 422 validation messages |
| 104-231 | `DemoApiClient` | `login`, `logout`, `readiness`, `quick_questions`, `quick_answer`, `conversations`, `conversation_turns`, `stream_chat` (renew once on 401), `_call`, `_auth_headers`, `_renew`, `_store_tokens`, `_clear` |

**Danger notes:** Tokens kept in memory only.

### `scripts/demo_smoke_test.py` (303 lines)
**Purpose:** End-to-end HTTP smoke test of a running API with the demo accounts (auth, scope, tokens, quick questions, history, refresh rotation/replay, logout, health, headers, optional rate limit and chat stream).
**How to run:** `python -m scripts.demo_smoke_test [--base-url http://127.0.0.1:8090] [--client demo] [--head-user 0001] [--branch-user 0104] [--password ...] [--chat] [--rate-limit] [--rate-limit-requests 30]`. Password from `--password`, `DEMO_PASSWORD` or `docs/demo_accounts.local.md`.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-29 | Docstring | Scope |
| 39-45 | Constants | Defaults |
| 48-57 | `Report` | PASS/FAIL counter |
| 60-72 | `demo_password` | Source lookup |
| 75-85 | `login`, `bearer` | Helpers |
| 88-135 | `check_authentication` | Logins, wrong password 401, unknown client 401, branch outside rights 403, narrowing, no/forged token 401, client header mismatch 403 |
| 138-163 | `check_quick_questions` | q1/q3/q4 for both users; head vs branch totals differ |
| 166-175 | `check_history` | `/api/conversations` per user |
| 178-201 | `check_session_lifecycle` | Refresh rotation, replay ends session, logout 204 |
| 204-242 | `check_operations` | `/healthz`, `/readyz` checks set, `X-Request-ID`, nosniff, `no-store`, request-id echo, optional 429 |
| 245-265 | `check_chat` | One streamed question; expects `token` and final `done` |
| 268-299 | `main` | Run all, exit 0 only if every check passed |

**Danger notes:** Writes conversation-log rows (quick questions, `--rate-limit`). `--chat` calls the LLM (costs money). Development / demo data only.

### `scripts/test_complete_pipeline.py` (160 lines)
**Purpose:** Old manual end-to-end check (login, quick question, two streamed chats, a prompt-injection attempt). Prints, asserts nothing.
**How to run:** `python scripts/test_complete_pipeline.py` against `http://127.0.0.1:8090` (hard-coded, `:27`).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-21 | Docstring | Notes it uses the legacy login shape |
| 30-57 | Step 1 | Login with legacy `{"user_id", "password"}` body and a hard-coded demo password |
| 61-75 | Step 2 | Quick question q1 |
| 77-102 | Step 3 | Streamed conversational query |
| 104-127 | Step 3b | Streamed data query |
| 129-152 | Step 4 | Prompt injection, prints Guard output |

**Danger notes:** **Broken against the current API**: login now needs `client_id`, `username`, `password`, so step 1 gets HTTP 422 and the script stops (`:18-19`). Use `demo_smoke_test.py --chat` instead.

### `scripts/test_quick.py` (40 lines)
**Purpose:** Manual probe of `/api/chat/quick` (q1). Runs at import.
**How to run:** `python scripts/test_quick.py` (API at `localhost:8090`).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-18 | Docstring | |
| 23-40 | Module code | Legacy login, POST quick q1, print response |

**Danger notes:** Same legacy-login problem (HTTP 422). Hard-coded demo credential.

### `scripts/debug_stream.py` (62 lines)
**Purpose:** Print raw SSE lines of `/api/chat/stream` for "hello". Runs at import.
**How to run:** `python scripts/debug_stream.py` against `http://localhost:8096` (note: port **8096**, not 8090, `:34,44`).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-23 | Docstring | |
| 29-57 | `run` | Legacy login, stream, print lines, print HTTP error body |
| 62 | Call | `run()` at import |

**Danger notes:** Legacy login shape (422) and odd port; treat as obsolete.

### `scripts/test_sec.py` (41 lines)
**Purpose:** Run `output_sanitization_node` on two money-amount answers and print whether they are blocked.
**How to run:** `python scripts/test_sec.py` (needs Guard env config).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-21 | Docstring | |
| 26-31 | Imports | Adds repo root to `sys.path` |
| 33-41 | Module code | Build `AgentState`, run node, print result |

**Danger notes:** Calls the real Guard. Its docstring (`:6-8`) says the validator "fails open" if the Guard is unreachable; the current code fails **closed** by default (`tests/test_guard_policy_and_prompts.py:50-58`, setting `LLM_GUARD_FAIL_OPEN` default False), so with the Guard down the output is most likely reported as blocked rather than "not blocked".

### `scripts/test_golden.py` (29 lines)
**Purpose:** Print one golden value (Q040: 30-day z-score of Total Expenses, branch 001, 2025-07-15) from `vw_Anomalies`. Runs at import.
**How to run:** `python -m scripts.test_golden`.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-18 | Docstring | |
| 24-29 | Module code | `DatabaseService`, one fixed SELECT, print |

**Danger notes:** Read-only query against the live DB.

### `scripts/generate_golden_all_50.sql` (189 lines)
**Purpose:** SSMS script with one SELECT per golden question Q001-Q050 (anchor date 2025-07-15 / BS 2082-03-31) to produce ground-truth numbers for `run_50_questions_trace.py`.
**How to run:** open in SSMS on the data DB and execute.

| Lines | Section | What it does |
|---|---|---|
| 1-4 | Header | Anchor dates |
| 6-38 | Cat. 1 Q001-Q010 | Basic KPIs from `vw_MetricSnapshot`, branch 001 |
| 40-56 | Cat. 2 Q011-Q015 | Branch 001 vs 002. **Q013 has no query** (`:50-51`) |
| 58-75 | Cat. 3 Q016-Q020 | Ratios from `vw_RatioSnapshot` |
| 77-94 | Cat. 4 Q021-Q025 | Day/month/YoY changes |
| 96-113 | Cat. 5 Q026-Q030 | Account-head balances from `vw_BalanceTrend` |
| 115-132 | Cat. 6 Q031-Q035 | Rolling averages, trend, 12-month high/low |
| 134-151 | Cat. 7 Q036-Q040 | Z-scores from `vw_Anomalies` |
| 153-170 | Cat. 8 Q041-Q045 | Values by `date_bs` |
| 172-189 | Cat. 9 Q046-Q050 | Negative cases (other branch, fake metric, future date) |

**Danger notes:** Read-only.

### `scripts/run_50_questions_trace.py` (159 lines)
**Purpose:** Run the 50 golden questions through the agent with LangSmith tracing (project `COPOMIS_Golden_50_Trace`).
**How to run:** `python scripts/run_50_questions_trace.py`. Needs live DB, LLM providers, Guard, `LANGCHAIN_API_KEY`.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-26 | Docstring | |
| 33 | Path | Adds repo root to `sys.path` |
| 39-40 | Tracing env | `LANGCHAIN_TRACING_V2=true`, project name |
| 42-102 | `questions` | Q001-Q050 text, 9 categories |
| 105-155 | `run_all_traces` | Pick user `0005` for comparisons else `0104` (`:120-127`); legacy `UserService` context without `client_id`; append "(Context: Today's date is 2025-07-15)"; `graph.invoke` per question; print errors and continue |

**Danger notes:** Costs money; sends text to LangSmith. Uses the legacy single-tenant path (`UserService` reading legacy user tables, no `client_id`). With the least-privilege `infinity_app_reader` login it probably cannot read those tables; prefer `run_query_catalogue.py`.

### `scripts/run_query_catalogue.py` (371 lines)
**Purpose:** The current evaluation runner: every question of the CBS query catalogue Excel (sheet `Query Catalogue`, columns `Query ID`, `Sample User Question`) through the real agent as a real control-DB user, traced in LangSmith, results in JSON Lines, resumable.
**How to run:** (Guard reachable, e.g. `connect_guard_only.bat`; `LANGCHAIN_API_KEY` in `.env`) `python -m scripts.run_query_catalogue [--catalogue X.xlsx] [--answers expected.json] [--client demo] [--username 0001] [--project NAME] [--delay 15] [--rate-limit-wait 60] [--retries 2] [--ids Q0001 ...] [--start N] [--limit N] [--out data/eval_runs/run.jsonl] [--resume]`.

| Lines | Name/Section | What it does |
|---|---|---|
| 1-39 | Docstring | Usage and cost warning |
| 67-83 | Constants | Default catalogue/answers paths (on the original developer's OneDrive, `:67-70`), defaults, `CATALOGUE_SESSION_ID`, rate-limit markers |
| 86-110 | `CatalogueQuestion`, `read_catalogue` | Read rows with id + question |
| 113-118 | `read_expected_answers` | `{id, answer}` list -> dict |
| 121-130 | `configure_tracing` | Requires `LANGCHAIN_API_KEY`; sets tracing env |
| 133-142 | `check_guard` | gRPC `channel_ready_future` within 5 s or exit |
| 145-161 | `load_user` | Real user from control DB -> principal -> user context |
| 164-172 | `tools_called`, `is_rate_limited` | Helpers |
| 175-216 | `run_question` | New conversation id per question; run name/tags/metadata; `graph.ainvoke`; usage cost; result record |
| 219-235 | `run_with_retries` | Retry on 429-style errors |
| 238-270 | `already_done`, `read_records`, `append_record` | Robust JSONL resume/appends |
| 273-279 | `select` | `--ids`, `--start`, `--limit`, resume filter |
| 282-296 | `print_summary` | Totals: answered, errors, Guard refusals, tokens, cost, avg time |
| 299-321 | `parse_args` | CLI |
| 324-365 | `main` | Load, check, run loop with delay, Ctrl+C keeps results |
| 368-371 | Entry | UTF-8 stdout, `asyncio.run` |

**Danger notes:** Uses the LIVE system (SQL Server, Redis, LLM providers, Guard, LangSmith); costs money; writes the turns to the conversation log of the chosen user (`:21-23`). Always pass `--catalogue` (default path only exists on the original laptop). Output default `data/eval_runs/catalogue_<stamp>.jsonl` (`:331`).

### `scripts/load/k6_guard_load_test.js` (220 lines)
**Purpose:** k6 gRPC load test of the Guard: 70% `ScanInput` (20% of them attacks), 20% `ScanOutput`, 10% `Health`.
**How to run:** `k6 run --insecure-skip-tls-verify --env GRPC_HOST=localhost:50050 --env PROFILE=load scripts/load/k6_guard_load_test.js` with `GRPC_TOKEN` set in the environment (the Guard bearer token; required, `:21-24`). Profiles `smoke`, `load`, `stress`, `concurrency_step`, `fixed` (`VUS`, `DURATION`).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-11 | Metrics | Trends, rates, error counter |
| 13-18 | Setup | Load `../../proto/analytics_guard.proto` and `payloads.json` |
| 20-25 | Env | `GRPC_HOST` (default `10.3.5.12:50051`), `GRPC_TOKEN` required, `PROFILE` |
| 27-73 | `profiles` | Stage definitions |
| 75-82 | `options` | Thresholds: p95 < 5000 ms, success > 90% |
| 86-100 | Connect | TLS connect once per VU |
| 106-151 | ScanInput | Clean vs attack prompt; checks status; attack blocked rate |
| 153-186 | ScanOutput | Sample outputs |
| 188-215 | Health | 5 s timeout |
| 217-218 | Pacing | 50-150 ms sleep |

**Danger notes:** Generates real GPU load. The default host `10.3.5.12:50051` is an old address that points at a single replica port; replicas now run `--plaintext` on loopback (`scripts/launch_replicas.sh:226`) while the script connects with TLS, so always set `GRPC_HOST` to the load balancer (`localhost:50050` through a tunnel).

### `scripts/load/run_benchmarks.py` (164 lines)
**Purpose:** Run the k6 test in fixed tiers (1, 3, 5, 10, 15, 25 VUs) and write a summary report.
**How to run:** `GRPC_TOKEN=... GRPC_HOST=localhost:50050 python scripts/load/run_benchmarks.py` (k6 on PATH).

| Lines | Name/Section | What it does |
|---|---|---|
| 1-26 | Docstring | |
| 34-46 | Constants | Paths, `TIERS` |
| 49-81 | `run_tier` | `k6 run --insecure-skip-tls-verify --env PROFILE=fixed ... --summary-export=summary_vu_N.json` |
| 84-122 | `parse_summary` | Flatten one k6 summary |
| 125-160 | `main` | All tiers, 3 s pause, write `benchmark_report_data.json`, print table |

**Danger notes:** Load generator; overwrites `summary_vu_*.json` and `benchmark_report_data.json` in `scripts/load/`.

### `scripts/load/*.json` (data files)
- `payloads.json` (35 lines): 10 clean prompts, 5 attack prompts, 3 query/output pairs used by the k6 script.
- `baseline_report_data.json` and `benchmark_report_data.json` (277 lines each, identical content): per-tier results of an earlier (single-replica) run. Throughput flattens at about 4.5 req/s from 5 VUs; p95 grows from 439 ms (1 VU) to 7,971 ms (25 VUs); success 100% except 99.33% at 25 VUs.
- `scaled_benchmark_report_data.json` (277 lines): results after scaling to the replica cluster. About 12-13 req/s from 5 VUs; p95 266 ms (1 VU) to 2,420 ms (25 VUs); 100% success.
- `summary_vu_1/3/5/10/15/25.json` (120-124 lines): raw k6 `--summary-export` files of the latest tier run.
- `summary_step.json` (124 lines): raw k6 summary of a `concurrency_step` run (up to 30 VUs, 369 iterations, p95 about 6.75 s).

---

## 4. Test suite

### 4.1 How to run

```bash
# from the repo root (Windows: Git Bash or PowerShell)
.venv/Scripts/python.exe -m pytest -q            # whole suite (Linux: .venv/bin/python)
.venv/Scripts/python.exe -m pytest -q tests/test_auth_api.py   # one file
uv run pytest -q                                  # alternative
```

- `pyproject.toml:25-27`: only `tests/` is collected. `pytest-timeout` is **not** installed (`--timeout` is rejected).
- Tests are `unittest.TestCase` classes run by pytest; `python -m unittest discover tests` also works.
- 512 tests are collected (`pytest --collect-only`).
- **Important (speed and isolation):** several tests build LLM prompts. Prompt builders call `get_data_range_note()` / `get_dynamic_anchor_date()`, which try a real `SELECT MIN/MAX(date_ad) FROM vw_MetricSnapshot` on the SQL Server named in your `.env` (`app/services/copomis_data_service.py:799-822`). Failures are not cached, so every prompt build retries and waits for the connection timeout. Measured: `tests/test_flow_growth.py` alone takes about 80 s (single tests 20-31 s) and `tests/test_graph_async_sync.py` about 74 s on a laptop without the DB bridge. If the DB **is** reachable, those tests silently run a read-only query against it. A future fix is to patch `_load_date_range` in the affected tests (not done here).

### 4.2 Test files

| File | Lines | What it covers | Production module(s) | Notable fakes / technique |
|---|---|---|---|---|
| `tests/__init__.py` | 12 | Package marker | - | - |
| `tests/auth_support.py` | 227 | Shared fakes (see 4.3) | `app.auth.*` | `FakeRedis`, `FakeClock`, in-memory directory/catalog/throttle |
| `tests/test_auth_api.py` | 287 | HTTP login/refresh/logout, token checks, `X-Client-Id`, 401/403/422/429/503 | `app.api.main`, `app.api.auth`, `app.auth.factory`, `app.auth.token_service` | `TestClient`; `dependency_overrides` with `build_auth_service`; `jwt` forging |
| `tests/test_auth_login.py` | 160 | `AuthService.login`: scope, narrowing, identical failures, lockout per client+user, tenant separation | `app.auth.login_service`, `app.auth.scope` | `tests.auth_support` |
| `tests/test_auth_refresh.py` | 290 | Refresh rotation, replay kills family, max session age, deactivation, rights change at renewal, Redis store contract, outage | `app.auth.refresh_service`, `app.auth.refresh_store` | `FakeRedis`, `FakeClock`, `RedisError` |
| `tests/test_auth_tokens.py` | 240 | scrypt hasher; JWT issue/verify and many rejection cases; token settings validation | `app.auth.password`, `app.auth.token_service` | `Settings` without env file, `jwt` |
| `tests/test_chat_request.py` | 71 | Chat message trimmed, non-empty, max length; 422 before agent; demo client error text | `app.api.models`, `app.api.main`, `scripts.demo_api_client` | `TestClient` |
| `tests/test_control_engine.py` | 111 | Control DB engine needs DB+login+password; server default; never uses data login | `app.auth.factory` | mock captures connection URL |
| `tests/test_conversation_history.py` | 270 | History service and `/api/conversations` routes: ownership, pagination, 404/422/503/401, cross-client isolation | `app.services.conversation_history_service`, `app.models.conversation_history`, `app.api.main` | `FakeHistoryRepository` |
| `tests/test_conversation_log.py` | 260 | `persist_conversation_node` (tokens, cost, model, latency, violations) and SQL repository on SQLite | `app.agent.nodes.persist_conversation_node`, `app.repositories.sqlserver_conversation_repository`, `app.usage.pricing` | `FakeRepository`, `FakeCollector`, in-memory SQLite |
| `tests/test_conversation_scope.py` | 237 | Conversation log scoped by client AND user in INSERT, open-chat query, SQL Server list query text, writers | `app.repositories.sqlserver_conversation_*`, `app.services.direct_turn_log_service` | SQLite with attached `dbo`; SQL text/params captured |
| `tests/test_conversational_node.py` | 33 | Fixed replies (capabilities list every metric, identity, greeting, denial) | `app.agent.nodes.conversational_node` | none |
| `tests/test_copomis_queries.py` | 71 | Generated `ORDER BY` columns exist in `database/views/*.sql` (CAGR regression) | `app.services.copomis_data_service` | mock captures SQL |
| `tests/test_date_hint.py` | 47 | Finding BS dates in questions; hint text | `app.agent.date_hint` | none |
| `tests/test_demo_api_client.py` | 145 | Demo client login, headers, renewal on 401, SSE parsing | `scripts.demo_api_client` | `FakeApi` + `httpx.MockTransport` |
| `tests/test_export_openapi.py` | 81 | Exported schema routes, server URL, safe embedding, no secrets | `scripts.export_openapi` | real app schema |
| `tests/test_flow_growth.py` | 165 | Flow metrics get YoY not CAGR; catalog lookup; YoY on BS calendar in stored procedure; change signs; CAGR beginning date | `app.tools.copomis_tools`, `app.metric_definitions`, `app.prompts.comparison_prompt`, SQL files | mock data service; reads SQL files (slow, see 4.1) |
| `tests/test_graph_async_sync.py` | 99 | Graph compiles; conversational path via `invoke`, `ainvoke`, `astream` | `app.agent.graph` | patches `SecurityPipeline` and classifier; redis shim in `sys.modules` if missing (slow) |
| `tests/test_grounding.py` | 220 | Data answers only released with evidence from this turn; figure check; withheld turns not remembered; end-to-end apology | `app.agent.grounding`, `grounding_check_node`, `executor_call`, `save_memory_node`, graph | patches Guard, classifier, executor model, Redis memory |
| `tests/test_guard_policy_and_prompts.py` | 112 | Guard fail-closed default; fail-open only if chosen; executor prompts carry branch rules | `app.validator.llm_output_validator`, `app.security.pipeline`, `app.config`, `app.prompts` | `guard_stub` mock |
| `tests/test_llm_service.py` | 341 | Primary/fallback, timeouts, circuit breaker, streaming, callback injection, secondary config | `app.llm.service` | `FakeSyncAsyncClient`; class-level breaker reset in setUp/tearDown |
| `tests/test_login_throttle_and_guard.py` | 112 | Redis login throttle (fail-open on Redis outage, by design); pipeline fail-open/closed | `app.auth.throttle`, `app.security.pipeline` | local `FakeRedis` |
| `tests/test_memory_isolation.py` | 220 | Thread id per client/user/scope; Redis memory isolation; memory nodes; Redis settings; log redaction | `app.memory.*`, `app.agent.turn_config`, memory nodes, `app.logger.redaction` | local `FakeRedis`, mocked logger and Guard |
| `tests/test_metric_definitions.py` | 229 | `config/metrics.yaml` loader, resolver, sync plan, generated prompt text, `apply_metrics` report helpers | `app.metric_definitions`, `app.prompts.schema_context`, `scripts.apply_metrics` | heads/rows passed in |
| `tests/test_metric_prompts.py` | 93 | Glossary defines every DB metric; ratio prompt; tools request short column lists | `app.prompts.*`, `app.tools.copomis_tools` | mock data service |
| `tests/test_metrics.py` | 127 | In-process metrics collector and token budget service | `app.metrics.collector`, `app.metrics.token_budget` | none |
| `tests/test_middleware_and_health.py` | 193 | Request id, security headers, `no-store`, HSTS, access log redaction; `/healthz`, `/readyz` incl. Guard and parallel probes | `app.api.middleware`, `app.api.health` | tiny FastAPI app; `probes()` overrides |
| `tests/test_nepali_months.py` | 274 | Month spellings, month lookups by number, migration month names, FYTD opening, fallback reply, series month names | `app.models.nepali_calendar`, `copomis_tools`, `CopomisDataService`, SQL files, `graceful_fallback_node` | mock / captured SQL |
| `tests/test_operator_scripts.py` | 319 | `manage_control_db` on SQLite; `create_app_login` grant list covers all objects the app reads, no write rights; env helpers; `admin_db` credentials | `scripts.manage_control_db`, `scripts.create_app_login`, `scripts.admin_db` | SQLite with attached `control` DB |
| `tests/test_output_validator.py` | 63 | `validate`, `sanitizeOutput` (PII redaction), unreachable Guard rejects | `app.validator.llm_output_validator` | mocked Guard client |
| `tests/test_quick_questions.py` | 121 | Quick questions: branch scoping, head office, comparisons need both rights, no data source denied, bound params, no-data text | `app.api.quick_questions_handler`, `app.tenancy.data_source` | SQLite views + patched resolver |
| `tests/test_rate_limit.py` | 152 | Rule parsing, limiter, per-client+user keys, fail-open on Redis outage, 429 + Retry-After | `app.api.rate_limit` | `FakePipeline`, `FakeRedis` |
| `tests/test_scope_policy.py` | 123 | Institution-metric questions not sent to scope guard; reply texts | `app.agent.scope_policy`, `intent_classifier_node`, `app.prompts.scope_guard_response` | mocks |
| `tests/test_security.py` | 244 | Input sanitizer, PII detector, security pipeline (both failure policies) | `app.security.*` | `MockLogger`, mocked Guard |
| `tests/test_sqlserver_directory.py` | 114 | SQL user directory lookups, sorted rights, bound values, errors -> `DirectoryUnavailableError`; unconfigured fails closed | `app.auth.sqlserver_directory` | SQLite attached `control` |
| `tests/test_startup_checks.py` | 113 | Production start-up checks (CORS, fail-open, `sa`, control DB, audit, docs, rate limit, workers), no secrets in error | `app.startup_checks` | `Settings` without env file |
| `tests/test_summary_tools.py` | 346 | Summary SQL shape/bound values; metric totals, ratios (ratio of sums), series, breakdown, reconciliation, account balance; executor tool sets | `CopomisDataService`, `app.tools.summary_tools` | captured SQL, mocked service |
| `tests/test_tenancy.py` | 213 | `UserContext` branch checks, data-source resolver, tool isolation, turn config, prompt branch context | `app.services.user_service`, `app.tenancy.data_source`, `app.tools.copomis_tools`, `app.agent.turn_config` | mocked resolver/service |
| `tests/test_tool_budget.py` | 122 | Tool-call budget per question; data-range note in prompts | `tool_execution_node`, `copomis_data_service`, `balance_prompt` | `FakeTool`, patched settings |
| `tests/test_tool_output.py` | 134 | Tool result row/char caps stay valid JSON; prompt budget pruning | `app.agent.tool_output`, `app.agent.utils` | none |
| `tests/test_total_balance.py` | 129 | Total balance = sum of 90.* sub-heads, scoped; tool and prompt | `CopomisDataService.get_group_balance`, `copomis_tools` | `_execute` replaced |
| `tests/test_turn_safety.py` | 173 | Only Guard-passed text streamed; blocked turn not remembered; classifier gets sanitized text; budget routing; unknown tool | `app.api.main`, `save_memory_node`, `intent_classifier_node`, `app.agent.graph`, `tool_execution_node` | `FakeGraph` |
| `tests/test_usage_and_cost.py` | 163 | Usage callback and cost calculator (prefixes, unknown model, missing pricing file) | `app.usage.callback`, `app.usage.models`, `app.usage.pricing` | fake `LLMResult` |

### 4.3 `tests/auth_support.py` fakes

| Lines | Item | What it is |
|---|---|---|
| 44-51 | Constants | `TEST_KEY` (test-only HS256 key), `PASSWORD` and its scrypt `PASSWORD_HASH`, `REFRESH_TTL=3600`, `SESSION_MAX=43200`, `START_TIME`, `OPEN_BRANCHES=("001","014","022","501")` |
| 54-77 | `FakeRedis` | dict-backed `set` (records `ex`), `get`, `getdel`, `exists` |
| 80-91 | `FakeClock` | Callable clock moved only by `advance()` |
| 94-106 | `token_settings(**overrides)` | HS256, issuer `infinity-api`, audience `infinity-chat`, 900 s TTL, no leeway |
| 109-129 | `make_user(...)` | `UserRecord` builder (default active `sita` of `bank-a`) |
| 132-146 | `InMemoryUserDirectory` | `find_client`, `find_user`, `ping` |
| 149-156 | `InMemoryBranchCatalog` | `is_open_branch` over a fixed set |
| 159-177 | `InMemoryThrottle` | Locks after `max_failures` (default 3), never expires |
| 180-196 | `default_directory()` | Clients `bank-a`, `bank-b`, inactive `bank-off`; users incl. two different `ram`s (A-0093 / B-0093), inactive `gone`, rights-less `norights`, `ghost` of an inactive client |
| 199-227 | `build_auth_service(...)` | Wires real `RefreshService` + `RedisRefreshTokenStore(FakeRedis)` + `AuthService` around the fakes |

### 4.4 Current result of the suite

Run on 2026-12-08 on the developer laptop (Windows, `.venv` Python 3.13), with no database bridge open:

1. `.venv/Scripts/python.exe -m pytest -q -x --timeout=120` was **rejected** (`unrecognized arguments: --timeout=120`) because `pytest-timeout` is not installed.
2. `.venv/Scripts/python.exe -m pytest -q -x` was run under a 10-minute wall-clock limit. It **made progress the whole time and had no failure**, but the limit killed it at about 85% (about 430 of 512 tests, all passed so far). It was not hung, only slow (see 4.1).
3. The files that had not run yet (`test_summary_tools.py`, `test_tenancy.py`, `test_tool_budget.py`, `test_tool_output.py`, `test_total_balance.py`, `test_turn_safety.py`, `test_usage_and_cost.py`) were then run on their own:
   `99 passed, 1 warning, 14 subtests passed in 250.06s (0:04:10)`.
   The warning is a `StarletteDeprecationWarning` from `fastapi.testclient` (it suggests installing `httpx2`).

**Conclusion: no failing tests. All 512 collected tests passed across the two runs.** Without the DB bridge a full run takes roughly 14-15 minutes. Slowest tests measured: `tests/test_summary_tools.py::ExecutorToolSetTests::test_every_bound_tool_can_be_executed` (113.8 s) and `::test_each_executor_has_the_tools_of_its_field` (113.8 s), `tests/test_flow_growth.py` prompt tests (20-31 s each), `tests/test_graph_async_sync.py` (about 74 s for 2 tests). All of these wait on the failed SQL Server connection attempt in `_load_date_range`.

---

## 5. Gotchas, TODOs, hard-coded values, things not to do

**TODO/FIXME:** `grep -rnE "TODO|FIXME|XXX|HACK"` over `scripts/` and `tests/` finds **none**.

**Hard-coded hosts and ports**
| Where | Value |
|---|---|
| `scripts/deploy_to_gpu_server.sh:21` | Default SSH target `aryan.bhattarai@infodevelopers.local@192.168.10.121` (set `DEPLOY_SERVER`) |
| `scripts/connect_api_only.sh:16` | `192.168.10.121`, local/remote 8090 |
| `scripts/deploy/remote_deploy.sh:39-43` | Port 8090 (ignores a custom `API_PORT`) |
| `scripts/launch_all.sh:10-11,65-87,163` | `~/infinity_ai_guard`, `~/infinity_ai_main`, port 50050, ports grep list |
| `scripts/launch_main.sh:48` | default 8090 |
| `scripts/launch_replicas.sh:36-45` | defaults 3 replicas, 50051+, 50050 |
| `scripts/load_balancer.py:48-51` | 50050, 50051, 3, 10 workers |
| `scripts/run_streamlit.sh:9` | 8501 |
| `scripts/demo_api_client.py:30`, `scripts/export_openapi.py:40` | `http://localhost:8090` |
| `scripts/demo_smoke_test.py:271`, `scripts/test_complete_pipeline.py:27` | `http://127.0.0.1:8090` |
| `scripts/test_quick.py:25,33` | `http://localhost:8090` |
| `scripts/debug_stream.py:34,44` | `http://localhost:8096` (different port) |
| `scripts/load/k6_guard_load_test.js:20` | `10.3.5.12:50051` (old replica address) |
| `scripts/load/run_benchmarks.py:51` | `localhost:50050` |
| `scripts/run_query_catalogue.py:67-70` | Catalogue and answers paths on the original developer's OneDrive |
| `scripts/run_query_catalogue.py:74-75`, `scripts/demo_smoke_test.py:41-43` | Demo client `demo`, users `0001` (head office) and `0104` (branch) |

**Things that must not be done**
1. Do not start a second Guard cluster or a second load balancer (`python -m guard.load_balancer` or `scripts/load_balancer.py` by hand) while one runs: GPU out-of-memory and duplicate balancers silently sharing 50050 (`scripts/launch_replicas.sh:15-16,160-165`). Use `--status`, then `--stop`, then `--gpu`.
2. Do not use `run_api.sh` for the service; it runs in the foreground with no PID file and no proxy-header trust (`scripts/run_api.sh:18`). Use `launch_main.sh` / `launch_all.sh`.
3. Do not run `provision_demo.py` anywhere but development (it refuses unless `APP_ENV=development`, `scripts/provision_demo.py:212-214`).
4. Do not leave `SQL_ADMIN_USER`/`SQL_ADMIN_PASSWORD` in the server `.env` (`scripts/admin_db.py:6-7`); `create_app_login.py` may put them there (`:166-168`).
5. Do not deploy with uncommitted changes expecting them to ship: only the committed `ref` is shipped (`scripts/deploy_to_gpu_server.sh:25-32`).
6. Do not open a second database bridge (`-R 1433`); only one can hold it (`scripts/connect_api_only.sh:8-9`).
7. Do not copy `--insecure-skip-tls-verify` into application code (`scripts/load/run_benchmarks.py:21-22`).
8. Do not run `apply_metrics.py --apply/--recompute` or `run_all_aggregations.py` during office hours: they write to the shared live DB (`scripts/apply_metrics.py:16-18`).

**Other gotchas**
- No reboot survival: after a server reboot run `~/infinity_ai_main/launch_all.sh --start` (`scripts/launch_main.sh:10-11`).
- `remote_deploy.sh` wipes `docs/` on the server (`:46`) and never removes files dropped from git outside the wiped folders (e.g. `config/`).
- Deploy does not install new Python dependencies; if `pyproject.toml`/`uv.lock` changed, update the server `.venv` by hand before starting, otherwise the compile check passes but the API can fail at import (shown by `launch_main.sh` as "exited while starting").
- `launch_all.sh:64` comment is stale (the Guard launcher now refuses duplicates itself).
- `launch_main.sh --stop` without a PID file uses a broad `pkill -f "uvicorn app.api.main:app"` (`:169-170`).
- The LB's `Health` always says healthy when the upstream call fails (`scripts/load_balancer.py:110-111`).
- `run_all_aggregations.py` uses the app login (`SQL_USER`), which is read-only after `create_app_login.py`; likely permission error.
- `test_complete_pipeline.py`, `test_quick.py`, `debug_stream.py` use the removed legacy login body (`user_id` + password) and get HTTP 422; `run_50_questions_trace.py` uses the legacy single-tenant user path. They are obsolete; use `demo_smoke_test.py` and `run_query_catalogue.py`.
- `scripts/test_sec.py:6-8` docstring says fail-open; the code default is fail-closed.
- `generate_golden_all_50.sql:50-51` has no query for Q013.
- `baseline_report_data.json` and `benchmark_report_data.json` are identical; running `run_benchmarks.py` overwrites `benchmark_report_data.json` and the `summary_vu_*.json` files.
- Several unit tests try to reach the configured SQL Server through prompt builders (section 4.1), so the suite is slow without the DB bridge and touches the DB (read-only) when the bridge is up.
- `scripts/test_*.py` are not tests; pytest never collects them (`pyproject.toml:26-27`).

---

## 6. "How do I..." recipes

### Deploy a new version
1. On the laptop: `git status` must be clean; commit (and optionally tag) what you want to ship.
2. Run the unit tests: `.venv/Scripts/python.exe -m pytest -q`.
3. If routes/models changed: `python -m scripts.export_openapi` and commit the outputs.
4. If DB objects changed: run the needed SQL migrations on SQL Server first (by hand), and if the app reads a new view/table add it to `READ_OBJECTS` (`scripts/create_app_login.py:54-64`) and rerun `create_app_login.py`.
5. If dependencies changed: on the server update `~/infinity_ai_main/.venv` first.
6. `DEPLOY_SERVER=<you>@infodevelopers.local@192.168.10.121 scripts/deploy_to_gpu_server.sh [tag]`.
7. Check: `ssh <server> 'curl -s localhost:8090/readyz'`, and `~/infinity_ai_main/launch_all.sh --status`.
8. Make sure the DB bridge (`connect_gpu_server.bat`) is running, otherwise `/readyz` reports the data/control DB as down.
9. Rollback if needed: command in `scripts/deploy/remote_deploy.sh:15`, then `launch_all.sh --start`.

### Restart the API (on the server)
- API only: `cd ~/infinity_ai_main && ./launch_main.sh --stop && ./launch_main.sh --start` (then `./launch_main.sh --status`; logs `tail -f ~/infinity_ai_main/api.log`).
- Everything except Redis: `~/infinity_ai_main/launch_all.sh --restart`.
- Guard only: `~/infinity_ai_guard/scripts/launch_replicas.sh --stop && ~/infinity_ai_guard/scripts/launch_replicas.sh --gpu` (wait up to 4 min for models).

### Run the evaluation catalogue
1. Laptop `.env` with `LANGCHAIN_API_KEY`, DB access (bridge), Redis, Guard tunnel (`connect_guard_only.bat`, `LLM_GUARD_TARGET`).
2. Try a few: `python -m scripts.run_query_catalogue --catalogue "path/CBS_LLM_Query_Catalogue.xlsx" --limit 5`.
3. Full run: `python -m scripts.run_query_catalogue --catalogue ... --answers ... --out data/eval_runs/run1.jsonl --project <langsmith-project>`.
4. Continue after a stop: same command with `--resume --out data/eval_runs/run1.jsonl`.
5. Ground truth for the old 50 golden questions: run `scripts/generate_golden_all_50.sql` in SSMS.

### Create the least-privilege DB logins
1. Have an SQL administrator login (one that can create logins and grant).
2. Set `SQL_ADMIN_USER`/`SQL_ADMIN_PASSWORD` in the shell, or be ready to type them.
3. `python -m scripts.create_app_login` (add `--env-file /path/.env` to also update another env file).
4. Read the output: logins set or kept, number of granted objects, missing objects, audit rights.
5. Copy the new `SQL_USER`/`SQL_PASSWORD` and `SQL_AUDIT_*` values to the server `.env` if the script ran on a laptop; remove any `SQL_ADMIN_*` lines from the server `.env`; restart the API.
6. The control-DB reader (`infinity_control_reader`) for the `control` schema is created by `provision_demo.py` in development; for production a DBA must create it with SELECT on schema `control` only (same pattern as `scripts/provision_demo.py:86-107`) and set `CONTROL_SQL_*` in `.env`.

### Add a user (operator script)
1. Admin creds available (env or prompt).
2. If the bank is new: `python -m scripts.manage_control_db add-client himal-bank "Himal Bank"`.
3. Branch user: `python -m scripts.manage_control_db add-user --client himal-bank --user-id 0201 --username sita.sharma --full-name "Sita Sharma" --branches 014,022` (password typed twice, at least 10 characters).
4. Head-office user: same with `--all-branches` instead of `--branches`.
5. Check: `python -m scripts.manage_control_db list-users --client himal-bank`.
6. Later: `set-password`, `set-user-active --inactive`, `grant-branch`, `revoke-branch`, `set-all-branches --on/--off` (see `scripts/manage_control_db.py:9-19`).
7. Make sure the client id is listed in `DATA_SOURCE_CLIENT_IDS` in the server `.env`, otherwise its users can log in but data tools deny access.

### Run load tests (Guard)
1. Install k6; open a tunnel to the Guard load balancer so it is `localhost:50050`.
2. Export the Guard bearer token: `export GRPC_TOKEN=<value of LLM_GUARD_GRPC_TOKEN>` (never commit it).
3. Quick sanity: `k6 run --insecure-skip-tls-verify --env GRPC_HOST=localhost:50050 --env PROFILE=smoke scripts/load/k6_guard_load_test.js`.
4. Tiered benchmark: `GRPC_HOST=localhost:50050 python scripts/load/run_benchmarks.py` (writes `scripts/load/summary_vu_*.json` and `benchmark_report_data.json`).
5. Compare with `scripts/load/scaled_benchmark_report_data.json` (3-replica baseline). Only run against a test or quiet Guard: it loads the GPU used by production.

### Check that a launcher change is safe
On the server: `bash scripts/deploy/verify_launcher.sh` and `bash scripts/deploy/verify_guard_launcher.sh` (from the deployed `~/infinity_ai_main/scripts/`); both must end with "ALL ... CHECKS PASSED".
