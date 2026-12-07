# AgnoGuard Robust Full-Stack Launcher
$ErrorActionPreference = "Stop"

# 1. Environment & PATH setup
if ($env:Path -notlike "*C:\Program Files\nodejs*") {
    $env:Path = "C:\Program Files\nodejs;" + $env:Path
}

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "         Starting AgnoGuard             " -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

# 2. Cleanup orphaned processes on ports 8000 and 5173
foreach ($port in @(8000, 5173)) {
    $conns = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
    if ($conns) {
        foreach ($c in $conns) {
            if ($c.OwningProcess -and $c.OwningProcess -ne 0) {
                Write-Host "Cleaning up orphaned process ($($c.OwningProcess)) on port $port..." -ForegroundColor Yellow
                Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

# 3. The database first: starts Docker Desktop and the PostgreSQL container when needed
& (Join-Path $PSScriptRoot "ensure-database.ps1")
if ($LASTEXITCODE -ne 0) {
    Write-Error "AgnoGuard can't start without its database. Fix the problem above, then run this again."
    exit 1
}

# 3b. Start Backend
$backendDir = Join-Path $PSScriptRoot "backend"
$uvicornExe = Join-Path $backendDir ".venv\Scripts\uvicorn.exe"
# First run: create backend\.env (AI key, upload size, limits) from the documented example.
$backendEnv = Join-Path $backendDir ".env"
if (-not (Test-Path $backendEnv)) { Copy-Item (Join-Path $backendDir ".env.example") $backendEnv }

if (-not (Test-Path $uvicornExe)) {
    Write-Host "Backend virtual environment not found. Creating backend\.venv..." -ForegroundColor Yellow
    Push-Location $backendDir
    try {
        if (Get-Command uv -ErrorAction SilentlyContinue) {
            uv sync --frozen
        } else {
            $py = if (Get-Command py -ErrorAction SilentlyContinue) { "py -3.12" } else { "python" }
            Invoke-Expression "$py -m venv .venv"
            & (Join-Path $backendDir ".venv\Scripts\python.exe") -m pip install --upgrade pip
            & (Join-Path $backendDir ".venv\Scripts\python.exe") -m pip install -e .
        }
    } finally {
        Pop-Location
    }
}

if (-not (Test-Path $uvicornExe)) {
    Write-Error "Backend virtual environment setup failed at $uvicornExe"
    exit 1
}

Write-Host "Starting Backend API (FastAPI) on port 8000..." -ForegroundColor Cyan
$backendProc = Start-Process -FilePath $uvicornExe `
    -ArgumentList "app.main:app --host 127.0.0.1 --port 8000" `
    -WorkingDirectory $backendDir `
    -WindowStyle Minimized `
    -PassThru

# Wait up to 60 seconds for backend to be ready (it starts the database container first if needed;
# Docker Desktop must be running)
$backendReady = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 1
    try {
        $res = Invoke-WebRequest -Uri "http://127.0.0.1:8000/docs" -UseBasicParsing -TimeoutSec 2 -ErrorAction SilentlyContinue
        if ($res.StatusCode -eq 200) {
            $backendReady = $true
            break
        }
    } catch {}
}

if ($backendReady) {
    Write-Host "Backend API is LIVE at http://127.0.0.1:8000/docs" -ForegroundColor Green
} else {
    Write-Warning "Backend is starting up..."
}

# 4. Prepare and run Frontend
$frontendDir = Join-Path $PSScriptRoot "frontend"
Set-Location $frontendDir

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
}

if (-not (Test-Path "node_modules")) {
    Write-Host "Frontend dependencies not found. Running npm install..." -ForegroundColor Yellow
    if (Test-Path "package-lock.json") { npm.cmd ci } else { npm.cmd install }
}

Write-Host "`nFrontend Web UI: http://localhost:5173" -ForegroundColor Green
Write-Host "Press Ctrl+C at any time to stop both Frontend and Backend.`n" -ForegroundColor Gray

# Open browser
Start-Process "http://localhost:5173"

# 5. Run Frontend with auto-cleanup of backend on exit
try {
    npm.cmd run dev
} finally {
    Write-Host "`nStopping backend process..." -ForegroundColor Yellow
    if ($backendProc -and -not $backendProc.HasExited) {
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
    Write-Host "All AgnoGuard services stopped cleanly." -ForegroundColor Green
}
