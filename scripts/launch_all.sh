#!/bin/bash
# ==============================================================================
# INFINITY AI - MASTER SERVICE LAUNCHER
# Orchestrates startup order:
#   0. Redis (system service, short-term memory for the backend)
#   1. LLM Guard GPU Cluster (3 Replicas + Load Balancer on Port 50050)
#   2. Main Backend Project (FastAPI on Port 8090 or configured API_PORT)
# ==============================================================================

GUARD_DIR="$HOME/infinity_ai_guard"
MAIN_DIR="$HOME/infinity_ai_main"

port_open() {
    # port_open PORT: true if something accepts TCP connections on 127.0.0.1:PORT (no nc needed)
    (echo > "/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1
}

redis_url() {
    grep -E '^[[:space:]]*REDIS_URL=' "$MAIN_DIR/.env" | tail -n 1 | cut -d '=' -f2- | tr -d ' "\r'
}

redis_alive() {
    local url password hostport
    url="$(redis_url)"
    password="$(echo "$url" | sed -nE 's#^redis://[^:@]*:([^@]*)@.*#\1#p')"
    hostport="$(echo "$url" | sed -E 's#^redis://([^@]*@)?([^/]+).*#\2#')"
    REDISCLI_AUTH="$password" redis-cli -h "${hostport%%:*}" -p "${hostport##*:}" ping 2>/dev/null | grep -q PONG
}

ensure_redis() {
    if redis_alive; then
        echo "  [OK] Redis already running."
        return 0
    fi
    echo "  Redis not responding. Attempting to start redis-server..."
    sudo -n systemctl start redis-server 2>/dev/null || systemctl start redis-server 2>/dev/null || true
    local attempts=0
    while ! redis_alive; do
        sleep 1
        attempts=$((attempts + 1))
        if [ "$attempts" -ge 10 ]; then
            echo "[ERROR] Redis is not reachable using REDIS_URL from $MAIN_DIR/.env."
            echo "        Start it with: sudo systemctl start redis-server (and check the password in REDIS_URL)."
            return 1
        fi
    done
    echo "  [OK] Redis started."
}

start_all() {
    local custom_port="$1"
    echo "=================================================================="
    echo "       Starting Infinity AI System on GPU Server                  "
    echo "=================================================================="

    # --- Step 1: Ensure Redis is running ---
    echo ""
    echo "[Step 1/3] Checking Redis (short-term memory)..."
    ensure_redis || exit 1

    # --- Step 2: Start LLM Guard GPU Cluster ---
    echo ""
    echo "[Step 2/3] Launching 3-Replica LLM Guard Cluster (RTX 2080)..."
    # launch_replicas.sh does not check for running replicas: starting twice creates duplicates.
    if port_open 50050; then
        echo "  [OK] Guard cluster already answering on port 50050; leaving it untouched."
        echo "       (to restart it: $GUARD_DIR/scripts/launch_replicas.sh --stop, then run this again)"
    elif [ -f "$GUARD_DIR/scripts/launch_replicas.sh" ]; then
        "$GUARD_DIR/scripts/launch_replicas.sh" --gpu
    else
        echo "[ERROR] Guard launcher not found at: $GUARD_DIR/scripts/launch_replicas.sh"
        exit 1
    fi

    # Wait for Load Balancer on port 50050 to respond
    echo "Waiting for Load Balancer (Port 50050) to initialize..."
    local attempts=0
    local max_attempts=15
    while ! port_open 50050; do
        sleep 1
        attempts=$((attempts + 1))
        if [ "$attempts" -ge "$max_attempts" ]; then
            echo "[WARNING] Port 50050 not responding yet. Proceeding with backend startup..."
            break
        fi
    done
    if port_open 50050; then
        echo "  [OK] Guard Cluster active on port 50050."
    fi

    # --- Step 3: Start Main Backend Project ---
    echo ""
    echo "[Step 3/3] Launching Main Backend Project..."
    if [ -f "$MAIN_DIR/launch_main.sh" ]; then
        if ! "$MAIN_DIR/launch_main.sh" --start "$custom_port"; then
            echo "[ERROR] The backend did not start. See the messages above and $MAIN_DIR/api.log"
            exit 1
        fi
    else
        echo "[ERROR] Main launcher not found at: $MAIN_DIR/launch_main.sh"
        exit 1
    fi

    echo ""
    echo "=================================================================="
    echo "       System Startup Complete!                                   "
    echo "=================================================================="
    status_all
}

stop_all() {
    echo "=================================================================="
    echo "       Stopping Infinity AI System                                "
    echo "=================================================================="
    
    local failed=0

    # 1. Stop Main Backend first
    if [ -f "$MAIN_DIR/launch_main.sh" ]; then
        echo "[1/2] Stopping Main Backend..."
        "$MAIN_DIR/launch_main.sh" --stop || failed=1
    fi

    # 2. Stop Guard Cluster (every guard process of its folder, tracked or not)
    if [ -f "$GUARD_DIR/scripts/launch_replicas.sh" ]; then
        echo "[2/2] Stopping Guard Cluster..."
        "$GUARD_DIR/scripts/launch_replicas.sh" --stop || failed=1
    fi

    echo "(Redis is a shared system service and is left running on purpose.)"
    echo "=================================================================="
    if [ "$failed" -eq 0 ]; then
        echo "       Backend and Guard Cluster Stopped.                         "
    else
        echo "       STOP INCOMPLETE - see the messages above.                  "
    fi
    echo "=================================================================="
    status_all
    return "$failed"
}

status_all() {
    echo ""
    echo "=== Service Status Overview ==="
    if redis_alive; then
        echo "Redis (system service): running  [shared and password-protected; --stop leaves it running on purpose]"
    else
        echo "Redis (system service): NOT running"
    fi
    echo ""
    if [ -x "$GUARD_DIR/scripts/launch_replicas.sh" ]; then
        "$GUARD_DIR/scripts/launch_replicas.sh" --status || true
    else
        echo "Guard cluster: launcher not found at $GUARD_DIR/scripts/launch_replicas.sh"
    fi
    echo ""
    if [ -f "$MAIN_DIR/launch_main.sh" ]; then
        "$MAIN_DIR/launch_main.sh" --status || true
    fi
    echo ""
    if [ "${1:-}" = "--ports" ]; then
        echo "--- Listening Network Ports ---"
        ss -tlpn | grep -E '6379|50050|50051|50052|50053|8090|8080|8000' || echo "No standard service ports active."
    fi
    
    echo ""
    echo "--- GPU VRAM Utilization ---"
    nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader || true
    echo ""
}

case "$1" in
    --start)
        start_all "$2"
        ;;
    --stop)
        stop_all
        ;;
    --restart)
        stop_all || { echo "[ERROR] Not restarting: the stop was incomplete."; exit 1; }
        sleep 2
        start_all "$2"
        ;;
    --status)
        status_all "$2"
        ;;
    *)
        echo "Usage: $0 {--start [PORT]|--stop|--restart [PORT]|--status [--ports]}"
        echo "  Examples:"
        echo "    $0 --start          # Starts Guard cluster, then Main backend"
        echo "    $0 --start 8080     # Starts Guard cluster, then Main backend on port 8080"
        echo "    $0 --stop           # Stops all services cleanly"
        echo "    $0 --status         # Shows status of all ports and GPU VRAM"
        exit 1
        ;;
esac
