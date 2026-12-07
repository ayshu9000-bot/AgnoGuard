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

rem 2a. The database first: starts Docker Desktop and the PostgreSQL container when needed
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ensure-database.ps1"
if errorlevel 1 (
    echo.
    echo AgnoGuard can't start without its database. Fix the problem above, then run this again.
    pause
    exit /b 1
)

rem 2a2. Packages: installed only when missing
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-dependencies.ps1"
if errorlevel 1 (
    echo.
    pause
    exit /b 1
)
rem Android testing tools: offers to download missing ones. Optional, so the result is not checked.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-mobile-tools.ps1"

rem 2b. The backend, with its output in backend\backend.log so a failed start can be shown
echo Starting Backend API on port 8000...
set "PYTHONUNBUFFERED=1"
start "AgnoGuard API" /min cmd /c ".venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 > backend.log 2>&1"

rem 2c. Wait until it answers (up to 90 s); if it doesn't, show why instead of starting the UI against nothing
powershell -NoProfile -Command "$d=(Get-Date).AddSeconds(90); while((Get-Date) -lt $d){ try { if((Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:8000/docs).StatusCode -eq 200){ exit 0 } } catch {}; Start-Sleep -Seconds 1 }; exit 1"
if errorlevel 1 (
    echo.
    echo The backend did not start. The end of backend\backend.log:
    echo ----------------------------------------
    powershell -NoProfile -Command "Get-Content '%~dp0backend\backend.log' -Tail 25"
    echo ----------------------------------------
    pause
    exit /b 1
)
echo Backend API is running.

rem 3. Start Frontend (separate frontend.log, kept running in background)
cd /d "%~dp0frontend"
if not exist ".env" copy ".env.example" ".env" >nul

echo Starting Frontend UI on port 5173...
start "AgnoGuard UI" /min cmd /c "call npm.cmd run dev > frontend.log 2>&1"

powershell -NoProfile -Command "$d=(Get-Date).AddSeconds(60); while((Get-Date) -lt $d){ try { if((Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://localhost:5173).StatusCode -eq 200){ exit 0 } } catch {}; Start-Sleep -Seconds 1 }; exit 1"
if errorlevel 1 (
    echo.
    echo The frontend did not start. The end of frontend\frontend.log:
    echo ----------------------------------------
    powershell -NoProfile -Command "Get-Content '%~dp0frontend\frontend.log' -Tail 25"
    echo ----------------------------------------
    pause
    exit /b 1
)

echo.
echo  AgnoGuard is running in the background:
echo   - Frontend UI:  http://localhost:5173  (log: frontend\frontend.log)
echo   - Backend API:  http://127.0.0.1:8000   (log: backend\backend.log)
echo   - Run stop-agnoguard.cmd anytime to stop both.
echo.
start "" "http://localhost:5173"
powershell -NoProfile -Command "try { Add-Type -AssemblyName System.Windows.Forms; $n=New-Object System.Windows.Forms.NotifyIcon; $n.Icon=[System.Drawing.SystemIcons]::Information; $n.Visible=$true; $n.ShowBalloonTip(5000,'AgnoGuard Running','UI: http://localhost:5173 | API: http://127.0.0.1:8000',[System.Windows.Forms.ToolTipIcon]::Info); Start-Sleep -Milliseconds 1500; $n.Dispose() } catch {}"
exit /b 0
