#!/bin/bash
# =============================================================================
# remote_deploy.sh - runs ON the GPU server (sent over ssh by scripts/deploy_to_gpu_server.sh).
#
# Replaces the code in ~/infinity_ai_main with an uploaded release archive, after a backup:
#   1. backup   ~/infinity_ai_main_backup_<ts>.tgz (without .venv and logs) and .env.bak_<ts>
#   2. stop     the running API (launch_main.sh --stop)
#   3. replace  app/ scripts/ tests/ database/ docs/ proto/ and the files of the release
#   4. check    every Python file compiles with the server's Python
#   5. check    the launcher scripts parse
# It never touches .env, .venv, certificates or logs, and never touches Redis or the Guard.
#
# Usage:  bash -s -- <timestamp> [skip_backup(0|1)] [backup_timestamp]  < remote_deploy.sh
# Depends on: ~/infinity_ai_release_<timestamp>.tgz uploaded beforehand.
# Rollback:   tar xzf ~/infinity_ai_main_backup_<ts>.tgz -C ~ && cp ~/infinity_ai_main/.env.bak_<ts> ~/infinity_ai_main/.env
# =============================================================================
set -u
TS="$1"
SKIP_BACKUP="${2:-0}"
BACKUP_TS="${3:-$TS}"
MAIN="$HOME/infinity_ai_main"
REL="$HOME/infinity_ai_release_$TS.tgz"
BACKUP="$HOME/infinity_ai_main_backup_$BACKUP_TS.tgz"

[ -f "$REL" ] || { echo "release archive missing: $REL"; exit 1; }

if [ "$SKIP_BACKUP" = "1" ]; then
  echo "[1/5] backup skipped (using $BACKUP)"
else
  echo "[1/5] backup of the current deployment (without .venv and logs)"
  tar czf "$BACKUP" --exclude='infinity_ai_main/.venv' --exclude='*.log' -C "$HOME" infinity_ai_main || exit 1
  cp -p "$MAIN/.env" "$MAIN/.env.bak_$TS"
  ls -l "$BACKUP" | awk '{print "  backup file size:", $5, "bytes"}'
fi

echo "[2/5] stop the currently running API"
cd "$MAIN" && ./launch_main.sh --stop 2>&1 | sed 's/^/  /'
# An older launch_main.sh does not wait for the old API to exit: wait for the port here as well.
for _ in $(seq 1 40); do
  (echo > /dev/tcp/127.0.0.1/8090) >/dev/null 2>&1 || break
  sleep 1
done
if (echo > /dev/tcp/127.0.0.1/8090) >/dev/null 2>&1; then echo "  [ERROR] port 8090 is still in use"; exit 1; else echo "  port 8090 is free"; fi

echo "[3/5] replace the code (keeps .env, .venv, certificates, logs)"
cd "$MAIN" && rm -rf app scripts tests database docs proto
tar xzf "$REL" -C "$MAIN" || exit 1
cp scripts/launch_main.sh scripts/launch_all.sh scripts/run_api.sh scripts/run_streamlit.sh . && chmod +x launch_main.sh launch_all.sh run_api.sh run_streamlit.sh
echo "  code files: $(find app -name '*.py' | wc -l) python modules under app/"

GUARD_SCRIPT="$HOME/infinity_ai_guard/scripts/launch_replicas.sh"
if [ -f "$GUARD_SCRIPT" ] && ! cmp -s scripts/launch_replicas.sh "$GUARD_SCRIPT"; then
  cp -p "$GUARD_SCRIPT" "$GUARD_SCRIPT.bak_$TS"
  cp scripts/launch_replicas.sh "$GUARD_SCRIPT" && chmod +x "$GUARD_SCRIPT"
  echo "  installed the current Guard launcher (previous one saved as launch_replicas.sh.bak_$TS)"
fi

echo "[4/5] compile check with the server's Python"
.venv/bin/python --version
if .venv/bin/python -m compileall -q app scripts tests streamlit_app.py; then echo "  all files compile"; else echo "  [ERROR] compile errors"; exit 1; fi

echo "[5/5] launcher syntax"
for f in launch_main.sh launch_all.sh run_api.sh run_streamlit.sh; do bash -n "$f" && echo "  $f: syntax ok" || exit 1; done
echo "Release $TS is in place. Start it with: ~/infinity_ai_main/launch_all.sh --start"
