@echo off
REM Stops the API started on this laptop (run_api.bat or a background uvicorn).
powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'uvicorn app\.api\.main' }; if ($p) { $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Write-Host ('Stopped ' + $p.Count + ' API process(es).') } else { Write-Host 'No local API is running.' }"
