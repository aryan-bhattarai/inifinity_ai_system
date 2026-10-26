@echo off
REM Launches the Streamlit frontend with the project's virtual environment.
REM Do not use a bare "streamlit run": on this machine that resolves to Anaconda's
REM interpreter, which lacks the project's dependencies (redis, langgraph, ...).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Create it and install requirements.txt first.
    exit /b 1
)
".venv\Scripts\python.exe" -m streamlit run streamlit_app.py %*
