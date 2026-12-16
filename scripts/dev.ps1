param(
    [int]$Port = 8765,
    [int]$BackendPort = 8767,
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) { throw 'Run scripts/setup.ps1 first' }
$novelDevArgs = @('--port', $Port, '--backend-port', $BackendPort)
if ($NoBrowser) { $novelDevArgs += '--no-browser' }
& './.venv/Scripts/python.exe' scripts/dev.py @novelDevArgs
exit $LASTEXITCODE
