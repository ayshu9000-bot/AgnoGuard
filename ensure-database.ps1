# AgnoGuard: make sure the database is up before the backend starts.
# - SQLite (no AGNOGUARD_DATABASE_URL in backend\.env): nothing to do.
# - PostgreSQL in Docker: start Docker Desktop if it isn't running, start the agnoguard-postgres
#   container (and let Docker restart it from now on), then wait until it accepts connections.
# Exit code 0 = ready, 1 = not ready (the reason is printed).
$ErrorActionPreference = "Continue"  # native commands report through exit codes; PS 5.1 would abort on their stderr
$container = "agnoguard-postgres"
$envFile = Join-Path $PSScriptRoot "backend\.env"

# 1. Which database does the backend use?
$dbUrl = $null
if (Test-Path $envFile) {
    $line = Get-Content $envFile | Where-Object { $_ -match '^\s*AGNOGUARD_DATABASE_URL\s*=\s*\S' } | Select-Object -Last 1
    if ($line) { $dbUrl = ($line -split '=', 2)[1].Trim() }
}
if (-not $dbUrl -or $dbUrl -notmatch '^postgres') {
    Write-Host "Database: SQLite (nothing to start)." -ForegroundColor Green
    exit 0
}
$port = if ($dbUrl -match '@[^:/]+:(\d+)/') { [int]$Matches[1] } else { 5432 }

function Test-Docker {
    docker info --format '{{.ServerVersion}}' *> $null
    return $LASTEXITCODE -eq 0
}

# 2. Docker Desktop
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "Docker is not installed, but backend\.env uses PostgreSQL in Docker." -ForegroundColor Red
    Write-Host "Install Docker Desktop, or comment out AGNOGUARD_DATABASE_URL in backend\.env to use SQLite." -ForegroundColor Yellow
    exit 1
}
if (-not (Test-Docker)) {
    $candidates = @(
        (Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\DockerDesktop\Docker Desktop.exe")
    )
    $exe = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $exe) {
        Write-Host "Docker Desktop is not running and could not be found to start it. Start it by hand." -ForegroundColor Red
        exit 1
    }
    Write-Host "Starting Docker Desktop (this can take a minute)..." -ForegroundColor Cyan
    Start-Process -FilePath $exe -WindowStyle Minimized
    $deadline = (Get-Date).AddSeconds(180)
    while (-not (Test-Docker)) {
        if ((Get-Date) -gt $deadline) {
            Write-Host "Docker Desktop did not start within 3 minutes. Open it, wait until it says 'Engine running', then start AgnoGuard again." -ForegroundColor Red
            exit 1
        }
        Start-Sleep -Seconds 3
    }
    Write-Host "Docker Desktop is running." -ForegroundColor Green
}

# 3. The database container
$exists = docker ps -a --filter "name=^$container$" --format '{{.Names}}'
if (-not $exists) {
    Write-Host "The $container container does not exist. Create it once with:  cd backend; .venv\Scripts\python -m app.pgsetup" -ForegroundColor Red
    exit 1
}
docker update --restart unless-stopped $container *> $null   # from now on Docker starts it by itself
docker start $container *> $null

# 4. Wait until PostgreSQL accepts connections
$deadline = (Get-Date).AddSeconds(60)
while ($true) {
    docker exec $container pg_isready -q *> $null
    if ($LASTEXITCODE -eq 0) { break }
    if ((Get-Date) -gt $deadline) {
        Write-Host "The database container started but PostgreSQL is not answering. See: docker logs $container" -ForegroundColor Red
        exit 1
    }
    Start-Sleep -Seconds 1
}
Write-Host "Database: PostgreSQL ready on port $port." -ForegroundColor Green
exit 0
