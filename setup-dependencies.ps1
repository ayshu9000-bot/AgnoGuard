# AgnoGuard: install the backend and frontend packages when they are missing. Used by both launchers.
# Nothing is reinstalled once present. After a package is added or updated, run `uv sync` in backend
# or `npm ci` in frontend yourself. Exit code 0 = ready, 1 = not ready (the reason is printed).
# Keep this file ASCII: Windows PowerShell 5.1 misreads UTF-8 without a BOM.
$ErrorActionPreference = "Continue"  # native commands report through exit codes
$backendDir = Join-Path $PSScriptRoot "backend"
$frontendDir = Join-Path $PSScriptRoot "frontend"
if ($env:Path -notlike "*$env:ProgramFiles\nodejs*") { $env:Path = "$env:ProgramFiles\nodejs;" + $env:Path }

function Stop-Setup($message) {
    Write-Host $message -ForegroundColor Red
    exit 1
}

foreach ($dir in @($backendDir, $frontendDir)) {
    $envFile = Join-Path $dir ".env"
    if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $dir ".env.example") $envFile }
}

$venv = Join-Path $backendDir ".venv"
if (-not (Test-Path (Join-Path $venv "Scripts\uvicorn.exe"))) {
    Write-Host "Installing backend packages (first start only)..." -ForegroundColor Yellow
    Push-Location $backendDir
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv sync --frozen
    } else {
        if (Get-Command py -ErrorAction SilentlyContinue) { py -3.12 -m venv .venv }
        elseif (Get-Command python -ErrorAction SilentlyContinue) { python -m venv .venv }
        else { Pop-Location; Stop-Setup "Python 3.12 is not installed. Install it, then start AgnoGuard again." }
        $python = Join-Path $venv "Scripts\python.exe"
        if (Test-Path $python) { & $python -m pip install --upgrade pip; & $python -m pip install -e . }
    }
    $failed = $LASTEXITCODE -ne 0
    Pop-Location
    if ($failed -or -not (Test-Path (Join-Path $venv "Scripts\uvicorn.exe"))) {
        Stop-Setup "Backend packages could not be installed (Python 3.12 is needed). See the messages above, delete backend\.venv and try again."
    }
}

# vite is the last thing the start needs: a half-finished install is installed again
if (-not (Test-Path (Join-Path $frontendDir "node_modules\.bin\vite.cmd"))) {
    if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { Stop-Setup "Node.js is not installed. Install Node.js 20 or later, then start AgnoGuard again." }
    Write-Host "Installing frontend packages (first start only)..." -ForegroundColor Yellow
    Push-Location $frontendDir
    if (Test-Path "package-lock.json") { npm.cmd ci } else { npm.cmd install }
    $failed = $LASTEXITCODE -ne 0
    Pop-Location
    if ($failed) { Stop-Setup "Frontend packages could not be installed. See the messages above." }
}
exit 0
