@echo off
REM Launches the FastAPI backend with the project's virtual environment.
REM Needs Redis on REDIS_URL (see docs\demo.md: "docker start redis-local") and the control DB
REM settings in .env (python -m scripts.provision_demo fills them in for development).
REM Do not use a bare "uvicorn": it may resolve to another interpreter without the dependencies.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Create it and install requirements.txt first.
    exit /b 1
)
".venv\Scripts\python.exe" -m uvicorn app.api.main:app --host 0.0.0.0 --port 8090 %*
