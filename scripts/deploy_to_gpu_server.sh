#!/bin/bash
# =============================================================================
# deploy_to_gpu_server.sh - deploys COMMITTED code to the GPU server and restarts the API.
#
# Run from the project root on your laptop (Git Bash, WSL or Linux):
#     scripts/deploy_to_gpu_server.sh              # deploys HEAD
#     scripts/deploy_to_gpu_server.sh v1.2         # deploys a tag / branch / commit
#     DEPLOY_NO_START=1 scripts/deploy_to_gpu_server.sh   # replace the code but do not start
#
# What it does: git archive <ref> -> scp -> scripts/deploy/remote_deploy.sh (backup, stop, replace,
# compile check) -> ~/infinity_ai_main/launch_all.sh --start (idempotent: Redis and the Guard
# cluster are left alone if already running). Only committed code is deployed (git archive), so
# stray files, .env and credentials cannot go along; line endings are pinned by .gitattributes.
#
# Needs: key-based ssh to the server (no password prompts), a clean working tree.
# NOT done here (do it by hand): changing the server's .env, and opening the database bridge
# (connect_gpu_server.bat) which the server needs to reach SQL Server.
# =============================================================================
set -euo pipefail

SERVER="${DEPLOY_SERVER:-aryan.bhattarai@infodevelopers.local@192.168.10.121}"
REF="${1:-HEAD}"
cd "$(git rev-parse --show-toplevel)"

if ! git diff --quiet || ! git diff --cached --quiet; then
    echo "Uncommitted changes. Commit first: only committed code is deployed." >&2
    exit 1
fi

TS="$(date +%Y%m%d_%H%M%S)"
ARCHIVE="$(mktemp -d)/release_$TS.tgz"
git archive --format=tar.gz "$REF" -o "$ARCHIVE"
echo "Deploying $(git rev-parse --short "$REF") ($(du -k "$ARCHIVE" | cut -f1) KB) to $SERVER"

scp -q -o BatchMode=yes "$ARCHIVE" "$SERVER:~/infinity_ai_release_$TS.tgz"
LOCAL_SUM="$(sha256sum "$ARCHIVE" | cut -c1-16)"
REMOTE_SUM="$(ssh -o BatchMode=yes "$SERVER" "sha256sum ~/infinity_ai_release_$TS.tgz | cut -c1-16")"
[ "$LOCAL_SUM" = "$REMOTE_SUM" ] || { echo "Upload checksum mismatch ($LOCAL_SUM vs $REMOTE_SUM)" >&2; exit 1; }

ssh -o BatchMode=yes "$SERVER" "bash -s -- $TS" < scripts/deploy/remote_deploy.sh

if [ "${DEPLOY_NO_START:-0}" != "1" ]; then
    ssh -o BatchMode=yes "$SERVER" "cd ~/infinity_ai_main && ./launch_all.sh --start"
fi
echo "Done. Check: ssh $SERVER 'curl -s localhost:8090/readyz'"
