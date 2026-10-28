#!/bin/bash
# =============================================================================
# verify_guard_launcher.sh - self-test of scripts/launch_replicas.sh (Linux). Safe to run on the
# live GPU server: it uses fake guard modules in a temporary folder on throwaway ports (18150-18153)
# and the launcher only ever touches processes started from its OWN folder, which one check proves.
#
#   scripts/deploy/verify_guard_launcher.sh
#
# Checks: start, status, a second start is refused, stop kills tracked AND untracked processes
# (lost PID files, a duplicate load balancer), stop with nothing running, a crash at start leaves
# nothing behind, a slow shutdown is waited for, processes run in their own session, and processes
# of another folder are never touched. Exit code 0 only if everything passed.
# =============================================================================
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAUNCHER="$HERE/../launch_replicas.sh"
T="$(mktemp -d)"
OTHER="$(mktemp -d)"
FAILS=0
LB=18150; B1=18151; B2=18152; FOREIGN=18199

cleanup() {
    (cd "$T" && ./scripts/launch_replicas.sh --stop) >/dev/null 2>&1
    [ -n "${FOREIGN_PID:-}" ] && kill "$FOREIGN_PID" 2>/dev/null
    rm -rf "$T" "$OTHER"
}
trap cleanup EXIT

check() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then echo "  [PASS] $name"; else echo "  [FAIL] $name"; FAILS=$((FAILS + 1)); fi; }
port_open() { (echo > "/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1; }
port_closed() { ! port_open "$1"; }
run() { (cd "$T" && ./scripts/launch_replicas.sh "$@"); }
procs() { pgrep -f -- "-m guard\.(server|load_balancer)" | while read -r p; do [ "$(readlink /proc/$p/cwd 2>/dev/null)" = "$T" ] && echo "$p"; done | wc -l; }

# --- sandbox: copy of the launcher, a "python", and fake guard modules
mkdir -p "$T/scripts" "$T/.venv/bin" "$T/guard" "$OTHER/guard"
cp "$LAUNCHER" "$T/scripts/launch_replicas.sh"; chmod +x "$T/scripts/launch_replicas.sh"
ln -s "$(command -v python3)" "$T/.venv/bin/python"
printf 'GUARD_REPLICAS=2\nGUARD_BASE_PORT=%s\nGUARD_LB_PORT=%s\nGUARD_START_TIMEOUT=20\nGUARD_STOP_TIMEOUT=10\n' "$B1" "$LB" > "$T/.env.guard"
touch "$T/guard/__init__.py" "$OTHER/guard/__init__.py"
cat > "$T/guard/server.py" <<'PY'
import os, signal, socket, sys, time
port = int(sys.argv[sys.argv.index("--port") + 1])
mode = open(os.path.join(os.getcwd(), "mode")).read().strip()
if mode == "crash":
    print("fake guard.server: simulated crash (CUDA out of memory)", file=sys.stderr); sys.exit(2)
def stop(*_):
    if mode == "slow": time.sleep(2)
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", port)); s.listen()
while True: s.accept()[0].close()
PY
cat > "$T/guard/load_balancer.py" <<'PY'
import os, signal, socket, sys
port = int(os.environ.get("GUARD_LB_PORT", "50050"))
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)  # like gRPC: many can share a port
s.bind(("127.0.0.1", port)); s.listen()
while True: s.accept()[0].close()
PY
cp "$T/guard/server.py" "$OTHER/guard/server.py"; echo normal > "$OTHER/mode"
echo normal > "$T/mode"

echo "0. a guard process belonging to ANOTHER folder (stands in for the real cluster)"
(cd "$OTHER" && setsid nohup python3 -m guard.server --port $FOREIGN >/dev/null 2>&1 < /dev/null & echo $! > "$OTHER/pid")
FOREIGN_PID=$(cat "$OTHER/pid"); sleep 1
check "the foreign process is running"           port_open $FOREIGN

echo "1. start and status"
check "start succeeds"                           run --cpu
check "load balancer and both replicas listen"   bash -c "(echo > /dev/tcp/127.0.0.1/$LB) && (echo > /dev/tcp/127.0.0.1/$B1) && (echo > /dev/tcp/127.0.0.1/$B2)"
check "exactly 3 guard processes (2 + 1 LB)"     bash -c "[ $(procs) -eq 3 ]"
check "status says complete (exit code 0)"       run --status
check "pid files exist"                          bash -c "[ -f '$T/logs/pids/load_balancer.pid' ] && [ -f '$T/logs/pids/replica_0.pid' ]"
LBPID=$(cat "$T/logs/pids/load_balancer.pid")
check "a replica is its own session, no tty"     bash -c "p=\$(cat '$T/logs/pids/replica_0.pid'); [ \"\$(ps -o sid= -p \$p | tr -d ' ')\" = \"\$p\" ] && [ \"\$(ps -o tty= -p \$p | tr -d ' ')\" = '?' ]"

echo "2. a second start"
check "is refused"                               bash -c "! (cd '$T' && ./scripts/launch_replicas.sh --cpu)"
check "says why"                                 bash -c "(cd '$T' && ./scripts/launch_replicas.sh --cpu 2>&1) | grep -q 'already running'"
check "created no extra processes"               bash -c "[ $(procs) -eq 3 ]"

echo "3. lost tracking (what happened on the server): bad PID files plus a duplicate load balancer"
printf '999999\n' > "$T/logs/pids/replica_0.pid"; printf '999998\n' > "$T/logs/pids/replica_1.pid"
(cd "$T" && GUARD_LB_PORT=$LB setsid nohup python3 -m guard.load_balancer >/dev/null 2>&1 < /dev/null &)
sleep 1
check "4 processes now (one duplicate LB)"       bash -c "[ $(procs) -eq 4 ]"
check "status reports it is not complete"        bash -c "! (cd '$T' && ./scripts/launch_replicas.sh --status)"
check "stop succeeds"                            run --stop
check "stop killed ALL of them"                  bash -c "[ $(procs) -eq 0 ]"
check "the ports are free"                       bash -c "for p in $LB $B1 $B2; do ! (echo > /dev/tcp/127.0.0.1/\$p) 2>/dev/null || exit 1; done"
check "no stale pid files"                       bash -c "! ls '$T'/logs/pids/*.pid 2>/dev/null | grep -q ."
check "the other folder's process is untouched"  port_open $FOREIGN

echo "4. stop and status with nothing running"
check "stop is fine"                             run --stop
check "status says stopped (exit code 1)"        bash -c "! (cd '$T' && ./scripts/launch_replicas.sh --status)"
check "status says STOPPED"                      bash -c "(cd '$T' && ./scripts/launch_replicas.sh --status) | grep -q STOPPED"

echo "5. a replica that crashes at start"
echo crash > "$T/mode"
check "start fails (exit code)"                  bash -c "! (cd '$T' && ./scripts/launch_replicas.sh --cpu)"
check "it shows the reason"                      bash -c "(cd '$T' && ./scripts/launch_replicas.sh --cpu 2>&1) | grep -q 'CUDA out of memory'"
check "nothing is left running"                  bash -c "[ $(procs) -eq 0 ]"

echo "6. slow shutdown"
echo slow > "$T/mode"
check "start succeeds"                           run --cpu
START=$(date +%s); check "stop waits for it" run --stop; ELAPSED=$(( $(date +%s) - START ))
check "stop took the slow time (${ELAPSED}s >= 2s)" [ "$ELAPSED" -ge 2 ]
check "everything is gone"                       bash -c "[ $(procs) -eq 0 ]"
check "the other folder's process is STILL untouched" port_open $FOREIGN

echo
if [ "$FAILS" -eq 0 ]; then echo "ALL GUARD LAUNCHER CHECKS PASSED"; else echo "$FAILS GUARD LAUNCHER CHECK(S) FAILED"; exit 1; fi
