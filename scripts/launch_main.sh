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

    echo "Starting FastAPI Backend on port $target_port (background)..."
    nohup uvicorn app.api.main:app --host 0.0.0.0 --port "$target_port" > "$DIR/api.log" 2>&1 &
    API_PID=$!
    echo "$API_PID" >> "$PID_FILE"
    echo "$target_port" > "$PORT_FILE"
    echo "  [OK] FastAPI Backend started on port $target_port (PID $API_PID)"
    echo "  URL:  http://localhost:$target_port/docs"
    echo "  Logs: tail -f $DIR/api.log"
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
