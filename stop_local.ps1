$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path $projectRoot 'data\byma-monitor.pid'
if (-not (Test-Path $pidFile)) {
    Write-Output 'El monitor no está iniciado.'
    exit 0
}

$processId = [int](Get-Content -LiteralPath $pidFile -Raw)
$process = Get-Process -Id $processId -ErrorAction SilentlyContinue
if ($process) {
    if ($process.ProcessName -notmatch '^python') {
        throw "El PID $processId no corresponde a Python. No se detuvo ningún proceso."
    }
    Stop-Process -Id $processId
    $process.WaitForExit(5000)
}
Remove-Item -LiteralPath $pidFile -Force
Write-Output 'BYMA Arbitrage Monitor detenido.'
