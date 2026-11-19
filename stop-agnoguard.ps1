# Stop all AgnoGuard background processes and free ports 8000 and 5173
Write-Host "Stopping all AgnoGuard processes..." -ForegroundColor Cyan

foreach ($port in @(8000, 5173)) {
    $connections = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
    if ($connections) {
        foreach ($conn in $connections) {
            $pidToKill = $conn.OwningProcess
            if ($pidToKill -and $pidToKill -ne 0) {
                Write-Host "Freeing port $port (Killing PID $pidToKill)..." -ForegroundColor Yellow
                Stop-Process -Id $pidToKill -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

Write-Host "AgnoGuard stopped. Ports 8000 and 5173 are now free." -ForegroundColor Green
