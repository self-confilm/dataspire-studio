<#
.SYNOPSIS
    One-click bootstrap for DataSpire Studio v3: Olist ETL, v3 ML/SHAP training, and FastAPI SPA server.
#>
param(
    [int]$Port = 8765,
    [switch]$ForceETL,
    [switch]$Retrain
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root

$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }

if ($ForceETL -or -not (Test-Path "data\warehouse\dataspire.db")) {
    Write-Host "=== [1/3] Running Olist 9-Table Multi-Mirror ETL ===" -ForegroundColor Cyan
    & $py -m engine.cli etl
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "=== [1/3] Warehouse DB already exists (use -ForceETL to rebuild) ===" -ForegroundColor Green
}

if ($Retrain -or -not (Test-Path "data\models\risk_model_v3.pkl")) {
    Write-Host "=== [2/3] Training v3 Multi-Model + OOF Platt Calibration + SHAP ===" -ForegroundColor Cyan
    & $py -m engine.cli train
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "=== [2/3] v3 Model ready (use -Retrain to rebuild) ===" -ForegroundColor Green
    & $py -m engine.cli status
}

Write-Host "=== [3/3] Launching DataSpire Studio v3 at http://127.0.0.1:$Port ===" -ForegroundColor Green
& $py -m engine.cli serve --host 127.0.0.1 --port $Port
