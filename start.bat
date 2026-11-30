@echo off
setlocal

rem ==== Environment variables (do not commit secrets) ====
if not defined MONITORING_ADMIN_TOKEN set MONITORING_ADMIN_TOKEN=local-demo-admin-token
if not defined API_LOG_INGEST_TOKEN set API_LOG_INGEST_TOKEN=local-demo-ingest-token
rem ==== Backend (FastAPI) ===========================
netstat -ano | findstr :8000 >nul
if %errorlevel%==0 (
  echo Backend already running on port 8000.
) else (
  start "Backend" cmd /c "cd backend && set MONITORING_ADMIN_TOKEN=%MONITORING_ADMIN_TOKEN% && set API_LOG_INGEST_TOKEN=%API_LOG_INGEST_TOKEN% && .\venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000"
)

rem ==== Demo services (order, payment, inventory) ====
netstat -ano | findstr :8001 >nul
if %errorlevel%==0 (
  echo Demo services already running.
) else (
  start "Demo Services" cmd /c "cd backend && set API_LOG_INGEST_TOKEN=%API_LOG_INGEST_TOKEN% && .\venv\Scripts\python.exe demo_services.py"
)

rem ==== Frontend (Vite dev server) ====================
netstat -ano | findstr :5173 >nul
if %errorlevel%==0 (
  echo Frontend already running on port 5173.
) else (
  start "Frontend" cmd /c "cd frontend && npm run dev -- --host 127.0.0.1"
)

rem ==== Open dashboard in default browser =============
start "" http://127.0.0.1:5173

endlocal