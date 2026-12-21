# Start the RAG3 backend on ONE fixed port.
# If the port is occupied, kill whatever holds it (whole process tree, so uvicorn
# --reload children die too), then re-check the SAME port until it is free.
#
# Usage:  powershell -ExecutionPolicy Bypass -File start_backend.ps1
#         (or double-click start_backend.bat)

$BACKEND_PORT = 8002          # keep in sync with API_URL in frontend/src/lib/api.ts
$MAX_WAIT_SECONDS = 60

$backendDir = Join-Path $PSScriptRoot "backend"
$python = Join-Path $backendDir "venv\Scripts\python.exe"
if (-not (Test-Path $python)) { Write-Error "venv not found at $python"; exit 1 }

function Get-PortOwners([int]$port) {
    Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique |
        Where-Object { $_ -gt 0 }
}

$waited = 0
while ($true) {
    $owners = @(Get-PortOwners $BACKEND_PORT)
    # A listener whose owning process no longer exists is a stale entry Windows
    # is still releasing; it will not block a new bind for long.
    $live = @($owners | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
    if ($live.Count -eq 0) { break }

    foreach ($procId in $live) {
        $name = (Get-Process -Id $procId -ErrorAction SilentlyContinue).ProcessName
        Write-Host "Port $BACKEND_PORT is occupied by PID $procId ($name) - stopping it..."
        taskkill /PID $procId /T /F *> $null
    }

    if ($waited -ge $MAX_WAIT_SECONDS) {
        Write-Error "Port $BACKEND_PORT still busy after $MAX_WAIT_SECONDS s. Close the program using it and retry."
        exit 1
    }
    Start-Sleep -Seconds 1
    $waited++
}

Write-Host "Port $BACKEND_PORT is free. Starting backend on http://localhost:$BACKEND_PORT ..."
Set-Location $backendDir
& $python -m uvicorn app.main:app --host 0.0.0.0 --port $BACKEND_PORT --reload
