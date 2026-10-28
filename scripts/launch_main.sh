#!/bin/bash
# =============================================================================
# launch_main.sh - start, stop and inspect the FastAPI backend (runs on the GPU server).
#
#   ./launch_main.sh --start [PORT]   start in the background (port: argument, $PORT, API_PORT in .env, 8090)
#   ./launch_main.sh --stop           stop it and WAIT until it has really exited
#   ./launch_main.sh --status         one line: running (PID, port) or stopped (exit code 0 / 3)
#
# Behaviour that matters:
#   - The API runs in its own session (setsid + nohup): closing your SSH session, a terminal or
#     a hangup signal cannot stop it. It does not survive a server reboot (see docs/deployment.md).
#   - --start refuses to start if the port is already in use, checks that the new process is still
#     alive after launching, and prints the end of the log if it died. It never says OK for a
#     process that is not running.
#   - --stop signals the whole process group (master and workers), waits up to STOP_TIMEOUT
#     seconds, then force-kills what is left.
#   - Behind a reverse proxy on the same machine (deploy/nginx) the real client address and scheme are
#     taken from X-Forwarded-* headers, trusted from 127.0.0.1 only.
#   - Settings read from .env: API_PORT, API_WORKERS (default 1).
# Depends on: .venv with uvicorn, curl (optional, for the readiness report after start).
# =============================================================================
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$DIR/.main_pids"
PORT_FILE="$DIR/.main_port"
STOP_TIMEOUT="${STOP_TIMEOUT:-40}"
GRACEFUL_SHUTDOWN_SECONDS=10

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

port_in_use() {
    (echo > "/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1
}

wait_for_exit() {
    # wait_for_exit PID SECONDS: true when the process is gone within the time
    local pid="$1" seconds="$2" waited=0
    while kill -0 "$pid" 2>/dev/null; do
        sleep 1
        waited=$((waited + 1))
        [ "$waited" -ge "$seconds" ] && return 1
    done
    return 0
}

wait_until_ready() {
    # wait_until_ready PORT PID: waits for the API to answer; fails fast if the process dies.
    local port="$1" pid="$2" attempts=0
    command -v curl >/dev/null 2>&1 || { echo "  (curl not installed: skipping the readiness check)"; return 0; }
    while ! curl -fsS "http://127.0.0.1:$port/healthz" >/dev/null 2>&1; do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "  [ERROR] The API process (PID $pid) exited while starting. Last log lines:"
            tail -n 15 "$DIR/api.log" 2>/dev/null | sed 's/^/    /'
            return 1
        fi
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
        while read -r pid; do
            if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
                echo "The backend is already running (PID $pid). Stop it first with: $0 --stop"
                return 1
            fi
        done < "$PID_FILE"
        rm -f "$PID_FILE"
    fi

    local target_port=$(get_configured_port "$1")
    if port_in_use "$target_port"; then
        echo "[ERROR] Port $target_port is already in use by another process."
        echo "        If it is an old backend still shutting down, wait a few seconds or run: $0 --stop"
        return 1
    fi

    local workers
    workers=$(get_env_value API_WORKERS 1)
    echo "Starting FastAPI Backend on port $target_port with $workers worker(s) (background)..."
    # setsid: own session, so a closing terminal / SSH session / SIGHUP cannot reach the API.
    setsid nohup uvicorn app.api.main:app --host 0.0.0.0 --port "$target_port" \
        --workers "$workers" --timeout-graceful-shutdown "$GRACEFUL_SHUTDOWN_SECONDS" \
        --proxy-headers --forwarded-allow-ips 127.0.0.1 \
        > "$DIR/api.log" 2>&1 < /dev/null &
    API_PID=$!
    echo "$API_PID" > "$PID_FILE"
    echo "$target_port" > "$PORT_FILE"

    sleep 2
    if ! kill -0 "$API_PID" 2>/dev/null; then
        echo "  [ERROR] The API process exited right after starting. Last log lines:"
        tail -n 15 "$DIR/api.log" | sed 's/^/    /'
        rm -f "$PID_FILE" "$PORT_FILE"
        return 1
    fi
    echo "  [OK] FastAPI Backend started on port $target_port (PID $API_PID)"
    echo "  Health: http://localhost:$target_port/healthz   Readiness: http://localhost:$target_port/readyz"
    echo "  Logs:   tail -f $DIR/api.log"
    if ! wait_until_ready "$target_port" "$API_PID"; then
        rm -f "$PID_FILE" "$PORT_FILE"
        return 1
    fi
    return 0
}

stop_services() {
    local port
    port=$(cat "$PORT_FILE" 2>/dev/null || get_configured_port "")
    if [ -f "$PID_FILE" ]; then
        echo "Stopping services listed in $PID_FILE..."
        while read -r pid; do
            [ -z "$pid" ] && continue
            if kill -0 "$pid" 2>/dev/null; then
                # The API is its own process group leader (setsid): signal master and workers together.
                kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
                echo "  Sent stop signal to process $pid, waiting for it to exit..."
                if wait_for_exit "$pid" "$STOP_TIMEOUT"; then
                    echo "  Process $pid exited"
                else
                    echo "  Process $pid did not exit within ${STOP_TIMEOUT}s: force-killing"
                    kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
                    wait_for_exit "$pid" 5 || true
                fi
            fi
        done < "$PID_FILE"
        rm -f "$PID_FILE" "$PORT_FILE"
    else
        echo "No $PID_FILE found. Attempting pkill..."
        pkill -f "uvicorn app.api.main:app" || true
        rm -f "$PORT_FILE"
    fi
    # The port is released a moment after the process ends; make sure a restart can bind it.
    local waited=0
    while port_in_use "$port" && [ "$waited" -lt 15 ]; do
        sleep 1
        waited=$((waited + 1))
    done
    if port_in_use "$port"; then
        echo "[WARNING] Port $port is still in use by another process."
        return 1
    fi
    echo "[OK] Stopped backend service (port $port is free)."
}

status_services() {
    # One line: "API: running (...)" / "API: stopped". Exit code 0 = running, 3 = stopped, 2 = port taken.
    local pid port
    pid=$(cat "$PID_FILE" 2>/dev/null)
    port=$(cat "$PORT_FILE" 2>/dev/null || get_configured_port "")
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        echo "API: running (PID $pid, port $port, $(ps -o pid= -g "$pid" | wc -l) processes)"
        return 0
    fi
    if port_in_use "$port"; then
        echo "API: stopped, but something else is listening on port $port"
        return 2
    fi
    echo "API: stopped"
    return 3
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
        echo "    $0 --stop           # Stops the backend and waits until it has exited"
        echo "    $0 --status         # Shows running status & PID"
        exit 1
        ;;
esac
