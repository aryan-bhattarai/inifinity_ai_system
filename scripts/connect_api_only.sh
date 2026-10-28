#!/bin/bash
# =============================================================================
# connect_api_only.sh - open a tunnel to the INFINITY API on the GPU server (Linux / macOS / Git Bash)
#
#   scripts/connect_api_only.sh your.name@infodevelopers.local
#   then use http://localhost:8090 (curl, Postman, python -m scripts.demo_smoke_test --base-url ...)
#
# Forwards ONLY the API port for one person. Do not add the database route (-R 1433): one bridge at a
# time can hold it (connect_gpu_server.bat). Keep it running while you work; Ctrl+C disconnects.
# =============================================================================
LOGIN="${1:-}"
if [ -z "$LOGIN" ]; then
    read -r -p "Your server login (name@infodevelopers.local): " LOGIN
fi
echo "Tunnel to the GPU server as $LOGIN. The API will be at http://localhost:8090"
exec ssh -N -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes -L 8090:localhost:8090 "$LOGIN@192.168.10.121"
