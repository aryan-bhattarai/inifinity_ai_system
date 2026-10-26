@echo off
title GPU Server Bridge
echo ====================================================================
echo        INFINITY AI - GPU SERVER BRIDGE (192.168.10.121)
echo ====================================================================
echo.
echo Forwarding ports securely over SSH:
echo   [API Backend]     -> http://localhost:8090/docs
echo   [LLM Guard gRPC]  -> localhost:50050
echo   [SQL Database]    -> Forwarded to GPU Server
echo.
echo Keep this window open while accessing GPU services.
echo Press Ctrl+C to disconnect.
echo ====================================================================
echo.
ssh -N -o ServerAliveInterval=30 -L 8090:localhost:8090 -L 50050:localhost:50050 -R 1433:192.168.50.62:1433 aryan.bhattarai@infodevelopers.local@192.168.10.121
