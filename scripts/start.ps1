param([int]$Port = 8765)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) { throw 'Run scripts/setup.ps1 first' }
if (-not (Test-Path -LiteralPath 'frontend/dist/index.html')) { throw 'Build frontend first: cd frontend; npm run build' }
Write-Host "Novel workbench: http://127.0.0.1:$Port (Ctrl+C to stop)"
& './.venv/Scripts/python.exe' -m uvicorn backend.main:app --host 127.0.0.1 --port $Port --no-access-log
