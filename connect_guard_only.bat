@echo off
REM Lets the API running on THIS laptop reach the LLM Guard on the GPU server (needed for chat questions).
REM Forwards only the Guard port (localhost:50050). It does NOT touch the API port or the database route,
REM so it does not clash with a locally running API (run_api.bat) or with connect_gpu_server.bat.
REM
REM Usage: connect_guard_only.bat [your.name@infodevelopers.local]
REM Then set LLM_GUARD_TARGET=tunneled in your local .env (it means 127.0.0.1:50050) and restart the API.
REM Keep this window open while you use chat. Ctrl+C disconnects.
title Guard tunnel (localhost:50050)
set LOGIN=%~1
if "%LOGIN%"=="" set LOGIN=aryan.bhattarai@infodevelopers.local
echo Forwarding localhost:50050 to the LLM Guard on the GPU server as %LOGIN% ...
ssh -N -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes -L 50050:localhost:50050 %LOGIN%@192.168.10.121
