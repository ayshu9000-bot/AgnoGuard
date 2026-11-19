@echo off
title Stopping AgnoGuard
echo Stopping all AgnoGuard background processes...

rem 1. Free port 8000 (Backend)
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8000') do (
    if not "%%a"=="" (
        echo Killing process %%a on port 8000...
        taskkill /f /pid %%a >nul 2>&1
    )
)

rem 2. Free port 5173 (Frontend)
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :5173') do (
    if not "%%a"=="" (
        echo Killing process %%a on port 5173...
        taskkill /f /pid %%a >nul 2>&1
    )
)

echo.
echo All AgnoGuard ports (8000 and 5173) have been freed successfully.
rem Done
