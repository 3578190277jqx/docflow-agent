$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "[1/3] Preparing fixtures & eval benchmark..." -ForegroundColor Cyan
Push-Location "$Root\backend"
uv run python scripts/generate_fixtures.py
uv run python evals/run_eval.py
Pop-Location

Write-Host "[2/3] Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\backend'; uv run uvicorn app.main:app --port 8000"

Write-Host "[3/3] Starting Vite frontend on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\frontend'; npm run dev"

Write-Host "DocFlow-Agent is starting. Open http://127.0.0.1:5173 in your browser." -ForegroundColor Green
