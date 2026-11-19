@echo off
setlocal
title AgnoGuard Launcher

rem Ensure Node.js is in PATH
set "PATH=C:\Program Files\nodejs;%PATH%"

echo ========================================
echo          Starting AgnoGuard
echo ========================================

rem 1. Free ports 8000 and 5173 if orphaned
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8000') do (
    if not "%%a"=="" taskkill /f /pid %%a >nul 2>&1
)
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :5173') do (
    if not "%%a"=="" taskkill /f /pid %%a >nul 2>&1
)

rem 2. Start Backend API
cd /d "%~dp0backend"
rem First run: create backend\.env (AI key, upload size, limits) from the documented example
if not exist ".env" copy ".env.example" ".env" >nul
echo Starting Backend API on port 8000...
start "AgnoGuard API" /min "%~dp0backend\.venv\Scripts\uvicorn.exe" app.main:app --host 127.0.0.1 --port 8000

rem 3. Start Frontend
cd /d "%~dp0frontend"
if not exist ".env" copy ".env.example" ".env" >nul

echo.
echo  AgnoGuard URLs:
echo   - Backend Docs: http://127.0.0.1:8000/docs
echo   - Frontend UI:  http://localhost:5173
echo.
echo  Press Ctrl+C or close this window to stop.
echo.
start "" "http://localhost:5173"
call npm.cmd run dev

rem Cleanup when closed
call "%~dp0stop-agnoguard.cmd"
