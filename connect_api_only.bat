@echo off
REM Opens a tunnel to the INFINITY API on the GPU server for ONE person (API only).
REM Usage: connect_api_only.bat your.name@infodevelopers.local
REM   then use http://localhost:8090  (curl, Postman, scripts\demo_smoke_test.py --base-url ...)
REM It forwards only the API port. Do NOT add the database route (-R 1433): only one person at a time can
REM hold it, and it belongs to connect_gpu_server.bat. Keep this window open while you work.
title INFINITY API tunnel (API only)
set LOGIN=%~1
if "%LOGIN%"=="" set /p LOGIN=Your server login (name@infodevelopers.local):
echo Tunnel to the GPU server as %LOGIN%. The API will be at http://localhost:8090
echo Press Ctrl+C to disconnect.
ssh -N -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes -L 8090:localhost:8090 %LOGIN%@192.168.10.121
