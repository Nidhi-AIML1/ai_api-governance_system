@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

rem ==== Load optional local backend\.env (never commit secrets) ====
if exist "backend\.env" (
  for /f "usebackq tokens=1,* delims==" %%A in ("backend\.env") do (
    set "K=%%~A"
    if not "!K!"=="" if not "!K:~0,1!"=="#" (
      if not defined !K! set "!K!=%%~B"
    )
  )
)

rem ==== Default local demo tokens if not set in environment ====
if not defined MONITORING_ADMIN_TOKEN set MONITORING_ADMIN_TOKEN=local-demo-admin-token
if not defined API_LOG_INGEST_TOKEN set API_LOG_INGEST_TOKEN=local-demo-ingest-token

rem ==== 1. Demo services (ports 8001-8003) ====
rem Start demo services first so /health endpoints are ready before backend auto-monitoring runs.
netstat -ano | findstr ":8001 " | findstr "LISTENING" >nul
if %errorlevel%==0 (
  echo Demo services already running.
) else (
  echo Starting Demo Services on ports 8001-8003 ...
  start "Demo Services (8001-8003)" /D "%~dp0backend" cmd /c "set API_LOG_INGEST_TOKEN=%API_LOG_INGEST_TOKEN%&& .\venv\Scripts\python.exe demo_services.py"
)

rem ==== 2. Backend (FastAPI on port 8000) ====
netstat -ano | findstr ":8000 " | findstr "LISTENING" >nul
if %errorlevel%==0 (
  echo Backend already running on port 8000.
) else (
  echo Starting Backend on http://127.0.0.1:8000 ...
  start "Governance Backend (8000)" /D "%~dp0backend" cmd /c "set MONITORING_ADMIN_TOKEN=%MONITORING_ADMIN_TOKEN%&& set API_LOG_INGEST_TOKEN=%API_LOG_INGEST_TOKEN%&& .\venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000"
)

rem ==== 3. Wait for Backend & register demo services idempotently ====
echo Waiting for Backend to respond...
set "BACKEND_READY=0"
for /L %%i in (1,1,20) do (
  curl.exe --noproxy "*" --silent --fail http://127.0.0.1:8000/services >nul 2>&1
  if !errorlevel! equ 0 (
    set "BACKEND_READY=1"
    goto :backend_ready
  )
  ping -n 2 127.0.0.1 >nul
)
:backend_ready
if "!BACKEND_READY!"=="1" (
  pushd "%~dp0backend"
  .\venv\Scripts\python.exe register_demo_services.py
  popd
) else (
  echo WARNING: Backend did not respond within 20s; skipping service registration.
)

rem ==== 4. Frontend (Vite on port 5173) ====
netstat -ano | findstr ":5173 " | findstr "LISTENING" >nul
if %errorlevel%==0 (
  echo Frontend already running on port 5173.
) else (
  echo Starting Frontend on http://127.0.0.1:5173 ...
  start "Governance Frontend (5173)" /D "%~dp0frontend" cmd /c "npm run dev -- --host 127.0.0.1"
)

rem ==== 5. Wait briefly for Frontend and open dashboard ====
for /L %%i in (1,1,20) do (
  curl.exe --noproxy "*" --silent --fail http://127.0.0.1:5173/ >nul 2>&1
  if !errorlevel! equ 0 goto :open_browser
  ping -n 2 127.0.0.1 >nul
)
:open_browser
start "" "http://127.0.0.1:5173"
echo Dashboard launched at http://127.0.0.1:5173

endlocal
