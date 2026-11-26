$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

# Fuerza una configuración local conocida aunque exista un .env de una versión anterior.
$env:APP_ENV = 'development'
$env:DATABASE_PATH = Join-Path $projectRoot 'data\byma_monitor.db'
$env:IOL_BASE_URL = 'https://api.iolinversiones.com'
$env:IOL_WS_URL = 'wss://stream-marketdata.invertironline.com'

$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $python = 'python'
}

& $python -m uvicorn monitor.api:app --host 127.0.0.1 --port 8000
