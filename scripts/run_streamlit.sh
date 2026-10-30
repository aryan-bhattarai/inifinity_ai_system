#!/bin/bash
# Starts the Streamlit demo in the background on port 8501; it keeps running after the terminal closes.
#   ./run_streamlit.sh          start (does nothing if it is already running)
#   ./run_streamlit.sh --stop   stop it
# Logs go to streamlit.log. It talks to the API at INFINITY_API_URL (default http://localhost:8090).
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

PORT=8501
LOG_FILE=streamlit.log
PROCESS_PATTERN="streamlit run streamlit_app.py"
STARTUP_WAIT_SECONDS=4

if [ "$1" = "--stop" ]; then
    if pkill -f "$PROCESS_PATTERN"; then
        echo "Streamlit stopped."
    else
        echo "Streamlit was not running."
    fi
    exit 0
fi

if pgrep -f "$PROCESS_PATTERN" > /dev/null; then
    echo "Streamlit is already running on port $PORT."
    exit 0
fi

source .venv/bin/activate
nohup setsid streamlit run streamlit_app.py --server.port "$PORT" --server.address 0.0.0.0 \
    --server.headless true "$@" > "$LOG_FILE" 2>&1 < /dev/null &
sleep "$STARTUP_WAIT_SECONDS"

if pgrep -f "$PROCESS_PATTERN" > /dev/null; then
    echo "Streamlit started on port $PORT (log: $LOG_FILE)."
else
    echo "Streamlit did not start. See $DIR/$LOG_FILE" >&2
    exit 1
fi
