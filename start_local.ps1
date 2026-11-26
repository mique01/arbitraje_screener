$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$dataDir = Join-Path $projectRoot 'data'
New-Item -ItemType Directory -Path $dataDir -Force | Out-Null

$pidFile = Join-Path $dataDir 'byma-monitor.pid'
if (Test-Path $pidFile) {
    throw 'El monitor parece estar iniciado. Ejecutá .\stop_local.ps1 primero.'
}

$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $python = (Get-Command python).Source
}

$stdout = Join-Path $dataDir 'byma-monitor.out.log'
$stderr = Join-Path $dataDir 'byma-monitor.err.log'
$process = Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','monitor.api:app','--host','127.0.0.1','--port','8000') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
Set-Content -LiteralPath $pidFile -Value $process.Id
Write-Output "BYMA Arbitrage Monitor iniciado (PID $($process.Id)) en http://127.0.0.1:8000"
