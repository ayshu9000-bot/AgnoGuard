@echo off
set "PATH=C:\Program Files\nodejs;%PATH%"
cd /d "%~dp0"

rem Free port 5173 if orphaned
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :5173') do (
    if not "%%a"=="" taskkill /f /pid %%a >nul 2>&1
)

echo Starting AgnoGuard Frontend...
call npm.cmd run dev
pause
