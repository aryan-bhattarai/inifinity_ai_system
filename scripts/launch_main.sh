#!/bin/bash
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$DIR/.main_pids"
PORT_FILE="$DIR/.main_port"

get_configured_port() {
    # 1. Custom CLI argument passed e.g. --start 8080
    if [ -n "$1" ]; then
        echo "$1"
        return
    fi
    # 2. Environment variable PORT
    if [ -n "$PORT" ]; then
        echo "$PORT"
        return
    fi
    # 3. Read API_PORT from .env if present
    if [ -f "$DIR/.env" ]; then
        local env_port=$(grep -E '^[[:space:]]*API_PORT=' "$DIR/.env" | tail -n 1 | cut -d '=' -f2 | tr -d ' "\r\n\t')
        if [ -n "$env_port" ]; then
            echo "$env_port"
            return
        fi
    fi
    # 4. Default fallback
    echo "8090"
}

get_env_value() {
    # get_env_value KEY DEFAULT: value of KEY from .env (quotes/CR stripped), else DEFAULT
    local value=""
    if [ -f "$DIR/.env" ]; then
        value=$(grep -E "^[[:space:]]*$1=" "$DIR/.env" | tail -n 1 | cut -d '=' -f2- | tr -d ' "\r\n\t')
    fi
    echo "${value:-$2}"
}

wait_until_ready() {
    # Waits for the API to answer, then prints its /readyz report (Redis, control DB, data DB, guard).
    local port="$1" attempts=0
    command -v curl >/dev/null 2>&1 || { echo "  (curl not installed: skipping the readiness check)"; return 0; }
    while ! curl -fsS "http://127.0.0.1:$port/healthz" >/dev/null 2>&1; do
        sleep 1
        attempts=$((attempts + 1))
        if [ "$attempts" -ge 60 ]; then
            echo "  [ERROR] API did not answer on port $port within 60s. See: tail -n 50 $DIR/api.log"
            return 1
        fi
    done
    echo "  [OK] API is up after ${attempts}s. Readiness report:"
    curl -sS "http://127.0.0.1:$port/readyz" | sed 's/^/    /'
    echo ""
}

start_services() {
    cd "$DIR"
    source .venv/bin/activate

    if [ -f "$PID_FILE" ]; then
        echo "Services may already be running. Checking PIDs in $PID_FILE..."
        while read -r pid; do
            if kill -0 "$pid" 2>/dev/null; then
                echo "Process $pid is still running. Stop services first with: $0 --stop"
                return 1
            fi
        done < "$PID_FILE"
        rm -f "$PID_FILE"
    fi

    local target_port=$(get_configured_port "$1")

    local workers
    workers=$(get_env_value API_WORKERS 1)
    echo "Starting FastAPI Backend on port $target_port with $workers worker(s) (background)..."
    nohup uvicorn app.api.main:app --host 0.0.0.0 --port "$target_port" --workers "$workers" > "$DIR/api.log" 2>&1 &
    API_PID=$!
    echo "$API_PID" >> "$PID_FILE"
    echo "$target_port" > "$PORT_FILE"
    echo "  [OK] FastAPI Backend started on port $target_port (PID $API_PID)"
    echo "  Health: http://localhost:$target_port/healthz   Readiness: http://localhost:$target_port/readyz"
    echo "  Logs:   tail -f $DIR/api.log"
    wait_until_ready "$target_port"
}

stop_services() {
    if [ -f "$PID_FILE" ]; then
        echo "Stopping services listed in $PID_FILE..."
        while read -r pid; do
            if kill -0 "$pid" 2>/dev/null; then
                kill "$pid" 2>/dev/null || true
                echo "  Killed process $pid"
            fi
        done < "$PID_FILE"
        rm -f "$PID_FILE"
        rm -f "$PORT_FILE"
    else
        echo "No $PID_FILE found. Attempting pkill..."
        pkill -f "uvicorn app.api.main:app" || true
        rm -f "$PORT_FILE"
    fi
    echo "[OK] Stopped backend service."
}

status_services() {
    echo "=== Infinity AI Backend Status ==="
    if [ -f "$PORT_FILE" ]; then
        echo "Configured Port: $(cat "$PORT_FILE")"
    fi
    ps -ef | grep -E 'uvicorn app.api.main' | grep -v grep || echo "No backend service currently running."
}

case "$1" in
    --start)
        start_services "$2"
        ;;
    --stop)
        stop_services
        ;;
    --status)
        status_services
        ;;
    *)
        echo "Usage: $0 {--start [PORT]|--stop|--status}"
        echo "  Examples:"
        echo "    $0 --start          # Uses API_PORT from .env (default 8090)"
        echo "    $0 --start 8080     # Starts explicitly on port 8080"
        echo "    $0 --stop           # Stops running backend"
        echo "    $0 --status         # Shows running status & PID"
        exit 1
        ;;
esac
