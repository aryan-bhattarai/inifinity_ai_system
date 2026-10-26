#!/usr/bin/env bash
# =====================================================================
# launch_replicas.sh — Launch multiple gRPC guard server replicas + LB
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
# STOP MODE: Kill all running replicas and load balancer
# ------------------------------------------------------------------
if [ "$STOP_MODE" = true ]; then
    echo "Stopping all guard processes..."
    
    if [ -f "$PID_DIR/load_balancer.pid" ]; then
        pid=$(cat "$PID_DIR/load_balancer.pid")
        echo "  Stopping Load Balancer (PID $pid)..."
        kill "$pid" 2>/dev/null || true
        rm -f "$PID_DIR/load_balancer.pid"
    fi

    for pidfile in "$PID_DIR"/replica_*.pid; do
        if [ -f "$pidfile" ]; then
            pid=$(cat "$pidfile")
            replica_name=$(basename "$pidfile" .pid)
            echo "  Stopping $replica_name (PID $pid)..."
            kill "$pid" 2>/dev/null || true
            rm -f "$pidfile"
        fi
    done
    echo "All guard processes stopped."
    exit 0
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
echo "  AnalyticsGuard — Scaled Deployment"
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

# 1. Start backend replicas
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
    echo "  → Replica $i started (PID $(cat $PID_FILE)), port :$PORT"
done

# Short pause for backends to bind
sleep 2

# 2. Start Load Balancer
LB_LOG="$LOG_DIR/load_balancer.log"
LB_PID_FILE="$PID_DIR/load_balancer.pid"
echo "Starting gRPC Load Balancer on port $LB_PORT..."

$PYTHON -m guard.load_balancer > "$LB_LOG" 2>&1 &
echo $! > "$LB_PID_FILE"
echo "  → Load Balancer started (PID $(cat $LB_PID_FILE)), port :$LB_PORT (TLS)"

echo ""
echo "================================================================="
echo "  Deployment Complete!"
echo "  Clients should connect to port :$LB_PORT with TLS."
echo "  To stop: ./scripts/launch_replicas.sh --stop"
echo "================================================================="
