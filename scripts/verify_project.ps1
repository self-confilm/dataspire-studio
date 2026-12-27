<#
.SYNOPSIS
    Full verification suite for DataSpire Studio v3 (Compile + SQL + ML/SHAP + Causal + DeepSeek + FastAPI + WS).
#>
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root

$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }

Write-Host "=== [1/2] Syntax & Bytecode Check ($py) ===" -ForegroundColor Cyan
& $py -m compileall -q engine server tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "=== [2/2] Running DataSpire Studio v3 Full Test Suite ===" -ForegroundColor Cyan
& $py -m unittest discover -s tests -p "test_*.py" -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "`n=== All Verification Checks Passed ===" -ForegroundColor Green
