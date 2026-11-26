$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$dataDir = Join-Path $projectRoot 'data'
New-Item -ItemType Directory -Path $dataDir -Force | Out-Null

# Fuerza una configuración local conocida aunque exista un .env de una versión anterior.
$env:APP_ENV = 'development'
$env:DATABASE_PATH = Join-Path $dataDir 'byma_monitor.db'
$env:IOL_BASE_URL = 'https://api.iolinversiones.com'
$env:IOL_WS_URL = 'wss://stream-marketdata.invertironline.com'

$pidFile = Join-Path $dataDir 'byma-monitor.pid'
if (Test-Path $pidFile) {
    $existingPid = [int](Get-Content -LiteralPath $pidFile -Raw)
    $existingProcess = Get-Process -Id $existingPid -ErrorAction SilentlyContinue
    if ($existingProcess) {
        throw "El monitor ya está iniciado (PID $existingPid). Ejecutá .\stop_local.ps1 primero."
    }
    Remove-Item -LiteralPath $pidFile -Force
}

$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $python = (Get-Command python).Source
}

$stdout = Join-Path $dataDir 'byma-monitor.out.log'
$stderr = Join-Path $dataDir 'byma-monitor.err.log'
$process = Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','monitor.api:app','--host','127.0.0.1','--port','8000') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
Set-Content -LiteralPath $pidFile -Value $process.Id

$healthy = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    Start-Sleep -Milliseconds 500
    if ($process.HasExited) { break }
    try {
        $response = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            $healthy = $true
            break
        }
    } catch {
        # El servidor todavía está iniciando.
    }
}

if (-not $healthy) {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    $details = if (Test-Path $stderr) { Get-Content -LiteralPath $stderr -Tail 20 | Out-String } else { 'Sin log de error.' }
    throw "El monitor no superó el control de salud.`n$details"
}

Write-Output "BYMA Arbitrage Monitor iniciado (PID $($process.Id)) en http://127.0.0.1:8000"
