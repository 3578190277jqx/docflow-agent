@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"

echo [DocFlow-Agent] Checking fixtures and eval benchmark...
if not exist "%ROOT%backend\fixtures\manifest.json" (
    pushd "%ROOT%backend"
    uv run python scripts/generate_fixtures.py
    popd
)
if not exist "%ROOT%backend\data\eval_report.json" (
    pushd "%ROOT%backend"
    uv run python evals/run_eval.py
    popd
)

echo [DocFlow-Agent] Starting FastAPI backend on http://127.0.0.1:8000 ...
start "DocFlow-Agent Backend (8000)" cmd /k "cd /d \"%ROOT%backend\" && uv run uvicorn app.main:app --port 8000"

echo [DocFlow-Agent] Starting Vite frontend on http://localhost:5173 ...
start "DocFlow-Agent Frontend (5173)" cmd /k "cd /d \"%ROOT%frontend\" && npm run dev"

timeout /t 3 /nobreak >nul
start "" "http://localhost:5173"
echo [DocFlow-Agent] Launched! Browser opening http://localhost:5173
endlocal
