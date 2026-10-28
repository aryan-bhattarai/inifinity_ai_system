#!/bin/bash
# =============================================================================
# verify_launcher.sh - self-test of scripts/launch_main.sh (Linux). Safe: it uses a fake uvicorn
# on a throwaway port (default 18090) in a temporary folder and never touches the real API.
#
#   scripts/deploy/verify_launcher.sh            # run on the server (or any Linux machine)
#
# Checks: normal start and stop; starting twice is refused; a busy port is refused; a process that
# dies at start is reported (never "OK"); stop waits for a SLOW shutdown and an immediate restart
# then works (the bug that once left the API dead after "[OK] started"); the API runs in its own
# session, detached from any terminal. Exit code 0 only if everything passed.
# =============================================================================
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAUNCHER="$HERE/../launch_main.sh"
PORT="${TEST_PORT:-18090}"
T="$(mktemp -d)"
FAILS=0

cleanup() {
    [ -f "$T/.main_pids" ] && while read -r p; do kill -KILL -- "-$p" 2>/dev/null; done < "$T/.main_pids"
    [ -n "${BUSY_PID:-}" ] && kill "$BUSY_PID" 2>/dev/null
    rm -rf "$T"
}
trap cleanup EXIT

check() {  # check "name" <command that must succeed>
    local name="$1"; shift
    if "$@" >/dev/null 2>&1; then echo "  [PASS] $name"; else echo "  [FAIL] $name"; FAILS=$((FAILS + 1)); fi
}
port_open() { (echo > "/dev/tcp/127.0.0.1/$PORT") >/dev/null 2>&1; }
port_closed() { ! port_open; }
pid_alive() { kill -0 "$(cat "$T/.main_pids" 2>/dev/null)" 2>/dev/null; }

# --- sandbox: a copy of the launcher, a fake .venv and a fake uvicorn
mkdir -p "$T/.venv/bin" "$T/fakebin"
cp "$LAUNCHER" "$T/launch_main.sh" && chmod +x "$T/launch_main.sh"
echo "export PATH=\"$T/fakebin:\$PATH\"" > "$T/.venv/bin/activate"
echo "API_PORT=$PORT" > "$T/.env"
cat > "$T/fakebin/uvicorn" <<'PY'
#!/usr/bin/env python3
import http.server, os, signal, sys, time
port = int(sys.argv[sys.argv.index("--port") + 1])
mode = open(os.path.join(os.environ["FAKE_DIR"], "mode")).read().strip()
if mode == "die":
    print("fake uvicorn: simulated crash at start", file=sys.stderr)
    sys.exit(3)
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"status":"ok"}'
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *args): pass
server = http.server.HTTPServer(("127.0.0.1", port), Handler)
def stop(*_):
    if mode == "slow":
        time.sleep(4)  # a slow graceful shutdown: the port stays bound meanwhile
    server.server_close(); sys.exit(0)
signal.signal(signal.SIGTERM, stop)
server.serve_forever()
PY
chmod +x "$T/fakebin/uvicorn"
export FAKE_DIR="$T"
run() { (cd "$T" && ./launch_main.sh "$@"); }

echo "1. normal start and stop"
echo normal > "$T/mode"
check "start succeeds"                          run --start
check "the API answers"                          curl -fsS "http://127.0.0.1:$PORT/healthz"
check "the process is alive"                     pid_alive
check "status says running (exit code 0)"        run --status
check "status prints the PID"                    bash -c "(cd '$T' && ./launch_main.sh --status) | grep -q 'running (PID'"
check "it is its own session leader (setsid)"    bash -c "[ \"\$(ps -o sid= -p $(cat "$T/.main_pids") | tr -d ' ')\" = \"$(cat "$T/.main_pids")\" ]"
check "it has no controlling terminal"           bash -c "[ \"\$(ps -o tty= -p $(cat "$T/.main_pids") | tr -d ' ')\" = '?' ]"
echo "2. starting twice"
check "a second start is refused"                bash -c "! (cd '$T' && ./launch_main.sh --start)"
check "the first one is still serving"           curl -fsS "http://127.0.0.1:$PORT/healthz"
echo "3. stop"
check "stop succeeds"                            run --stop
check "the port is free right after stop"        port_closed
check "no stale pid file is left"                bash -c "[ ! -f '$T/.main_pids' ]"
check "status now says stopped"                  bash -c "(cd '$T' && ./launch_main.sh --status) | grep -q 'API: stopped'"
check "status exit code is 3 (stopped)"          bash -c "(cd '$T' && ./launch_main.sh --status); [ \$? -eq 3 ]"

echo "4. busy port"
python3 -m http.server "$PORT" --bind 127.0.0.1 >/dev/null 2>&1 & BUSY_PID=$!
sleep 1
check "start is refused and says why"            bash -c "(cd '$T' && ./launch_main.sh --start 2>&1) | grep -q 'already in use'"
kill "$BUSY_PID" 2>/dev/null; wait "$BUSY_PID" 2>/dev/null; BUSY_PID=""
sleep 1

echo "5. a process that dies at start"
echo die > "$T/mode"
check "start reports the failure (exit code)"    bash -c "! (cd '$T' && ./launch_main.sh --start)"
check "it shows the log instead of saying OK"    bash -c "(cd '$T' && ./launch_main.sh --start 2>&1) | grep -q 'ERROR'"
check "no stale pid file is left"                bash -c "[ ! -f '$T/.main_pids' ]"

echo "6. slow shutdown, then an immediate restart (the failure that happened on the server)"
echo slow > "$T/mode"
check "start succeeds"                           run --start
START=$(date +%s)
check "stop waits for the slow exit"             run --stop
ELAPSED=$(( $(date +%s) - START ))
check "stop really took the slow shutdown time (${ELAPSED}s >= 3s)" [ "$ELAPSED" -ge 3 ]
check "the port is free when stop returns"       port_closed
check "an immediate start works"                 run --start
check "and the new API answers"                  curl -fsS "http://127.0.0.1:$PORT/healthz"
run --stop >/dev/null 2>&1

echo
if [ "$FAILS" -eq 0 ]; then echo "ALL LAUNCHER CHECKS PASSED"; else echo "$FAILS LAUNCHER CHECK(S) FAILED"; exit 1; fi
