#!/bin/bash
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
source .venv/bin/activate

# Read API_PORT from .env if present
if [ -f .env ]; then
    ENV_PORT=$(grep -E '^[[:space:]]*API_PORT=' .env | tail -n 1 | cut -d '=' -f2 | tr -d ' "\r\n\t')
fi
PORT="${PORT:-${ENV_PORT:-8090}}"

# Worker processes: API_WORKERS from .env (default 1). Extra uvicorn arguments still work.
if [ -f .env ]; then
    ENV_WORKERS=$(grep -E '^[[:space:]]*API_WORKERS=' .env | tail -n 1 | cut -d '=' -f2 | tr -d ' "\r\n\t')
fi
WORKERS="${WORKERS:-${ENV_WORKERS:-1}}"

exec uvicorn app.api.main:app --host 0.0.0.0 --port "$PORT" --workers "$WORKERS" "$@"
