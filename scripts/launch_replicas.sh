#!/usr/bin/env bash
# =====================================================================
# launch_replicas.sh - run the LLM Guard gRPC replicas and their load balancer
#
#   ./scripts/launch_replicas.sh --gpu        start (add --cpu for CPU inference)
#   ./scripts/launch_replicas.sh --stop       stop EVERY guard process of this folder, tracked or not
#   ./scripts/launch_replicas.sh --status     what is running (exit 0 only if the cluster is complete)
#
# Why it works the way it does (a first version lost track of its processes):
#   - Processes are found by what they ARE (python -m guard.server / guard.load_balancer started from
#     this project folder), not only by PID files, so a stale or overwritten PID file can never leave
#     a replica or a duplicate load balancer behind. Only processes of the current user whose working
#     directory is this folder are ever touched.
#   - --stop signals everything, waits, force-kills what is left, and fails if a port stays busy.
#   - Start refuses when guard processes or ports are already in use (a second set of replicas runs
#     out of GPU memory, and several load balancers can silently share port 50050).
#   - Start waits until every replica and the load balancer accept connections, and stops with the log
#     tail if one dies. Processes run in their own session (setsid): closing SSH cannot stop them.
# Config (.env.guard): GUARD_REPLICAS, GUARD_BASE_PORT, GUARD_LB_PORT, GUARD_GRPC_WORKERS,
#   GUARD_USE_GPU, GUARD_CUDA_DEVICE, GUARD_ONNX_*; GUARD_START_TIMEOUT (seconds, default 240).
# =====================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

# Load configuration from .env.guard
if [ -f ".env.guard" ]; then
    set -a
    source .env.guard
    set +a
fi

REPLICAS="${GUARD_REPLICAS:-3}"
BASE_PORT="${GUARD_BASE_PORT:-50051}"
LB_PORT="${GUARD_LB_PORT:-50050}"
GRPC_WORKERS="${GUARD_GRPC_WORKERS:-4}"
USE_GPU="${GUARD_USE_GPU:-false}"
CUDA_DEVICE="${GUARD_CUDA_DEVICE:-0}"
ONNX_INTRA="${GUARD_ONNX_INTRA_OP_THREADS:-4}"
ONNX_INTER="${GUARD_ONNX_INTER_OP_THREADS:-2}"
START_TIMEOUT="${GUARD_START_TIMEOUT:-240}"
STOP_TIMEOUT="${GUARD_STOP_TIMEOUT:-30}"

MODE=start
for arg in "$@"; do
    case "$arg" in
        --gpu)     USE_GPU="true" ;;
        --cpu)     USE_GPU="false" ;;
        --stop)    MODE=stop ;;
        --status)  MODE=status ;;
        *)         echo "Unknown argument: $arg"; exit 1 ;;
    esac
done

PID_DIR="$PROJECT_ROOT/logs/pids"
LOG_DIR="$PROJECT_ROOT/logs"
mkdir -p "$PID_DIR" "$LOG_DIR"
OWNER_UID="$(id -u)"

port_open() { (echo > "/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1; }

# PIDs of this user's guard processes that were started from THIS folder (tracked or not).
guard_pids() {
    local pid
    for pid in $(pgrep -u "$OWNER_UID" -f -- "-m guard\.(server|load_balancer)" || true); do
        [ "$(readlink "/proc/$pid/cwd" 2>/dev/null)" = "$PROJECT_ROOT" ] && echo "$pid"
    done
    return 0
}

all_ports() {
    echo "$LB_PORT"
    local i
    for i in $(seq 0 $((REPLICAS - 1))); do echo $((BASE_PORT + i)); done
}

describe_pid() { ps -o args= -p "$1" 2>/dev/null | sed -E 's#^[^ ]*python[0-9.]* -m ##' | cut -c1-60; }

# ------------------------------------------------------------------
# STATUS
# ------------------------------------------------------------------
if [ "$MODE" = status ]; then
    pids="$(guard_pids | tr '\n' ' ')"
    lb_count=0; complete=true
    for pid in $pids; do
        case "$(describe_pid "$pid")" in guard.load_balancer*) lb_count=$((lb_count + 1)) ;; esac
    done
    echo "Guard cluster ($PROJECT_ROOT):"
    if port_open "$LB_PORT" && [ "$lb_count" -ge 1 ]; then
        echo "  load balancer  :$LB_PORT   running ($lb_count process$([ "$lb_count" -gt 1 ] && echo "es, expected 1"))"
        [ "$lb_count" -gt 1 ] && complete=false
    else
        echo "  load balancer  :$LB_PORT   NOT running"; complete=false
    fi
    for i in $(seq 0 $((REPLICAS - 1))); do
        port=$((BASE_PORT + i))
        if port_open "$port"; then echo "  replica $i      :$port   running"; else echo "  replica $i      :$port   NOT running"; complete=false; fi
    done
    echo "  guard processes found: $(echo $pids | wc -w) (expected $((REPLICAS + 1)))"
    [ "$(echo $pids | wc -w)" -eq $((REPLICAS + 1)) ] || complete=false
    if [ -z "$pids" ]; then echo "  state: STOPPED"; exit 1; fi
    if [ "$complete" = true ]; then echo "  state: RUNNING (complete)"; exit 0; fi
    echo "  state: INCOMPLETE or duplicated - run: $0 --stop, then $0 --gpu"
    exit 1
fi

# ------------------------------------------------------------------
# STOP: tracked and untracked guard processes alike
# ------------------------------------------------------------------
stop_everything() {
    local pids pid tracked
    echo "Stopping all guard processes..."
    tracked=""
    for pidfile in "$PID_DIR"/load_balancer.pid "$PID_DIR"/replica_*.pid; do
        [ -f "$pidfile" ] && tracked="$tracked $(cat "$pidfile")"
    done
    pids="$(printf '%s\n' $tracked $(guard_pids) | sort -un | tr '\n' ' ')"
    for pid in $pids; do
        if kill -0 "$pid" 2>/dev/null; then
            echo "  Stopping PID $pid ($(describe_pid "$pid"))"
            kill -TERM "$pid" 2>/dev/null || true
        fi
    done
    local waited=0 remaining=""
    while [ "$waited" -lt "$STOP_TIMEOUT" ]; do
        remaining=""
        for pid in $pids; do kill -0 "$pid" 2>/dev/null && remaining="$remaining $pid"; done
        [ -z "$remaining" ] && break
        sleep 1; waited=$((waited + 1))
    done
    for pid in $remaining; do
        echo "  PID $pid did not exit within ${STOP_TIMEOUT}s: force-killing"
        kill -KILL "$pid" 2>/dev/null || true
    done
    rm -f "$PID_DIR"/load_balancer.pid "$PID_DIR"/replica_*.pid
    sleep 1
    local busy=""
    for port in $(all_ports); do port_open "$port" && busy="$busy $port"; done
    if [ -n "$busy" ]; then
        echo "[WARNING] These guard ports are still in use by another process:$busy"
        return 1
    fi
    echo "All guard processes stopped (ports free)."
}

if [ "$MODE" = stop ]; then
    stop_everything
    exit $?
fi

# ------------------------------------------------------------------
# START
# ------------------------------------------------------------------
existing="$(guard_pids | tr '\n' ' ')"
busy=""
for port in $(all_ports); do port_open "$port" && busy="$busy $port"; done
if [ -n "$existing" ] || [ -n "$busy" ]; then
    echo "[ERROR] The guard cluster is already running (processes: ${existing:-none}; busy ports:${busy:- none})."
    echo "        Starting a second set would run out of GPU memory and duplicate the load balancer."
    echo "        Check it with: $0 --status    Restart it with: $0 --stop && $0 --gpu"
    exit 1
fi

# Detect Python
PYTHON=""
if [ -f ".venv/bin/python" ]; then
    PYTHON=".venv/bin/python"
elif command -v python3 &>/dev/null; then
    PYTHON="python3"
else
    echo "ERROR: No Python interpreter found."
    exit 1
fi

echo "================================================================="
echo "  AnalyticsGuard - Scaled Deployment"
echo "================================================================="
echo "  Python:        $PYTHON"
echo "  LB Port:       $LB_PORT (External TLS entrypoint)"
echo "  Base Port:     $BASE_PORT"
echo "  Replicas:      $REPLICAS backend instances"
echo "  gRPC Workers:  $GRPC_WORKERS per replica"
echo "  GPU Mode:      $USE_GPU"
echo "  CUDA Device:   $CUDA_DEVICE"
echo "================================================================="
echo ""

GPU_FLAG=""
if [ "$USE_GPU" = "true" ]; then
    GPU_FLAG="--use-gpu --cuda-device $CUDA_DEVICE"
fi

fail_and_cleanup() {  # fail_and_cleanup "message" logfile
    echo "[ERROR] $1"
    [ -n "${2:-}" ] && tail -n 15 "$2" 2>/dev/null | sed 's/^/    /'
    stop_everything >/dev/null 2>&1 || true
    exit 1
}

wait_for_port() {  # wait_for_port PORT PID LOGFILE WHAT
    local port="$1" pid="$2" log="$3" what="$4" waited=0
    while ! port_open "$port"; do
        kill -0 "$pid" 2>/dev/null || fail_and_cleanup "$what (PID $pid) exited while starting." "$log"
        sleep 1; waited=$((waited + 1))
        [ "$waited" -ge "$START_TIMEOUT" ] && fail_and_cleanup "$what did not open port $port within ${START_TIMEOUT}s." "$log"
    done
    return 0  # a while loop's status is its last body command's: without this, set -e exits here
}

# 1. Start backend replicas (own session: independent of the SSH session that started them)
declare -a REPLICA_PIDS=()
for i in $(seq 0 $((REPLICAS - 1))); do
    PORT=$((BASE_PORT + i))
    LOG_FILE="$LOG_DIR/replica_${i}.log"
    PID_FILE="$PID_DIR/replica_${i}.pid"
    echo "Starting Replica $i on port $PORT..."
    setsid nohup $PYTHON -m guard.server \
        --port "$PORT" \
        --replica-id "$i" \
        --grpc-workers "$GRPC_WORKERS" \
        --onnx-intra-threads "$ONNX_INTRA" \
        --onnx-inter-threads "$ONNX_INTER" \
        --plaintext \
        $GPU_FLAG \
        > "$LOG_FILE" 2>&1 < /dev/null &
    echo $! > "$PID_FILE"
    REPLICA_PIDS+=("$!")
    echo "  -> Replica $i started (PID $(cat "$PID_FILE")), port :$PORT"
done

# 2. Wait until every replica accepts connections (models are loaded onto the GPU first)
echo "Waiting for the replicas to load their models (up to ${START_TIMEOUT}s)..."
for i in $(seq 0 $((REPLICAS - 1))); do
    wait_for_port $((BASE_PORT + i)) "${REPLICA_PIDS[$i]}" "$LOG_DIR/replica_${i}.log" "Replica $i"
    echo "  replica $i is ready"
done

# 3. Start the load balancer
LB_LOG="$LOG_DIR/load_balancer.log"
LB_PID_FILE="$PID_DIR/load_balancer.pid"
echo "Starting gRPC Load Balancer on port $LB_PORT..."
setsid nohup $PYTHON -m guard.load_balancer > "$LB_LOG" 2>&1 < /dev/null &
LB_PID=$!
echo $LB_PID > "$LB_PID_FILE"
wait_for_port "$LB_PORT" "$LB_PID" "$LB_LOG" "Load balancer"
echo "  -> Load Balancer ready (PID $LB_PID), port :$LB_PORT (TLS)"

echo ""
echo "================================================================="
echo "  Deployment Complete!"
echo "  Clients should connect to port :$LB_PORT with TLS."
echo "  Status: $0 --status      Stop: $0 --stop"
echo "================================================================="
