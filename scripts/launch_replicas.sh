#!/usr/bin/env bash
# =====================================================================
# launch_replicas.sh — Launch multiple gRPC guard server replicas
# =====================================================================
#
# Usage:
#   chmod +x scripts/launch_replicas.sh
#   ./scripts/launch_replicas.sh          # Uses .env.guard defaults
#   ./scripts/launch_replicas.sh --gpu    # Force GPU mode
#   ./scripts/launch_replicas.sh --stop   # Stop all replicas
#
# Each replica runs as a background process, logging to logs/replica_N.log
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

# Defaults (can be overridden by .env.guard or CLI)
REPLICAS="${GUARD_REPLICAS:-3}"
BASE_PORT="${GUARD_BASE_PORT:-50051}"
GRPC_WORKERS="${GUARD_GRPC_WORKERS:-4}"
USE_GPU="${GUARD_USE_GPU:-false}"
CUDA_DEVICE="${GUARD_CUDA_DEVICE:-0}"
ONNX_INTRA="${GUARD_ONNX_INTRA_OP_THREADS:-4}"
ONNX_INTER="${GUARD_ONNX_INTER_OP_THREADS:-2}"

# Parse CLI arguments
STOP_MODE=false
for arg in "$@"; do
    case "$arg" in
        --gpu)     USE_GPU="true" ;;
        --stop)    STOP_MODE=true ;;
        --cpu)     USE_GPU="false" ;;
        *)         echo "Unknown argument: $arg"; exit 1 ;;
    esac
done

PID_DIR="$PROJECT_ROOT/logs/pids"
LOG_DIR="$PROJECT_ROOT/logs"

mkdir -p "$PID_DIR" "$LOG_DIR"

# ------------------------------------------------------------------
# STOP MODE: Kill all running replicas
# ------------------------------------------------------------------
if [ "$STOP_MODE" = true ]; then
    echo "Stopping all guard replicas..."
    for pidfile in "$PID_DIR"/replica_*.pid; do
        if [ -f "$pidfile" ]; then
            pid=$(cat "$pidfile")
            replica_name=$(basename "$pidfile" .pid)
            if kill -0 "$pid" 2>/dev/null; then
                echo "  Stopping $replica_name (PID $pid)..."
                kill "$pid" 2>/dev/null || true
                sleep 1
                kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
            fi
            rm -f "$pidfile"
        fi
    done
    echo "All replicas stopped."
    exit 0
fi

# ------------------------------------------------------------------
# LAUNCH MODE: Start replicas
# ------------------------------------------------------------------

# Check for existing replicas
EXISTING=0
for pidfile in "$PID_DIR"/replica_*.pid; do
    if [ -f "$pidfile" ]; then
        pid=$(cat "$pidfile")
        if kill -0 "$pid" 2>/dev/null; then
            EXISTING=$((EXISTING + 1))
        else
            rm -f "$pidfile"
        fi
    fi
done

if [ "$EXISTING" -gt 0 ]; then
    echo "WARNING: $EXISTING replica(s) already running."
    echo "  Run '$0 --stop' first, or they will be left running."
    echo ""
fi

# Detect Python
PYTHON=""
if [ -f ".venv/bin/python" ]; then
    PYTHON=".venv/bin/python"
elif command -v python3 &>/dev/null; then
    PYTHON="python3"
elif command -v python &>/dev/null; then
    PYTHON="python"
else
    echo "ERROR: No Python interpreter found. Create a venv or install Python."
    exit 1
fi

echo "================================================================="
echo "  AnalyticsGuard — Launching $REPLICAS Replica(s)"
echo "================================================================="
echo "  Python:        $PYTHON"
echo "  Base Port:     $BASE_PORT"
echo "  Replicas:      $REPLICAS"
echo "  gRPC Workers:  $GRPC_WORKERS per replica"
echo "  GPU Mode:      $USE_GPU"
echo "  CUDA Device:   $CUDA_DEVICE"
echo "  ONNX Intra:    $ONNX_INTRA threads"
echo "  ONNX Inter:    $ONNX_INTER threads"
echo "================================================================="
echo ""

GPU_FLAG=""
if [ "$USE_GPU" = "true" ]; then
    GPU_FLAG="--use-gpu --cuda-device $CUDA_DEVICE"
fi

for i in $(seq 0 $((REPLICAS - 1))); do
    PORT=$((BASE_PORT + i))
    LOG_FILE="$LOG_DIR/replica_${i}.log"
    PID_FILE="$PID_DIR/replica_${i}.pid"

    echo "Starting Replica $i on port $PORT..."

    $PYTHON -m guard.server \
        --port "$PORT" \
        --replica-id "$i" \
        --grpc-workers "$GRPC_WORKERS" \
        --onnx-intra-threads "$ONNX_INTRA" \
        --onnx-inter-threads "$ONNX_INTER" \
        --plaintext \
        $GPU_FLAG \
        > "$LOG_FILE" 2>&1 &

    echo $! > "$PID_FILE"
    echo "  → Replica $i started (PID $(cat $PID_FILE)), log: $LOG_FILE"
done

echo ""
echo "All $REPLICAS replicas launched."
echo ""
echo "Port allocation:"
for i in $(seq 0 $((REPLICAS - 1))); do
    PORT=$((BASE_PORT + i))
    echo "  Replica $i → localhost:$PORT"
done
echo ""
echo "To stop all replicas: $0 --stop"
echo "To view logs:         tail -f $LOG_DIR/replica_*.log"
