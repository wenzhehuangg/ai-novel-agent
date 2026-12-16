$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
& './.venv/Scripts/python.exe' scripts/export_openapi.py --check
if ($LASTEXITCODE -ne 0) { throw 'API contract check failed' }
& './.venv/Scripts/python.exe' -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Backend tests failed' }
Push-Location -LiteralPath frontend
try {
    npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
    npm.cmd run test:e2e
    if ($LASTEXITCODE -ne 0) { throw 'Browser tests failed' }
} finally { Pop-Location }
