# CodeGuardian AI - one-step setup (Windows PowerShell)
# Run from this folder:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
Set-Location $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

Write-Host "`n[1/5] Creating virtual environment..." -ForegroundColor Cyan
if (-not (Test-Path $py)) { python -m venv .venv }
if (-not (Test-Path $py)) { Write-Host "Python not found. Install Python 3.11+ and try again." -ForegroundColor Red; exit 1 }

Write-Host "`n[2/5] Installing packages (takes a few minutes)..." -ForegroundColor Cyan
& $py -m pip install --upgrade pip --quiet
& $py -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host "Package install failed - see the error above." -ForegroundColor Red; exit 1 }

Write-Host "`n[3/5] Creating .env from .env.example..." -ForegroundColor Cyan
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

Write-Host "`n[4/5] Running tests (expect: 9 passed)..." -ForegroundColor Cyan
& $py -m pytest -q tests

Write-Host "`n[5/5] Scoring the scanner against the seeded repository..." -ForegroundColor Cyan
& $py evaluation\evaluate.py

Write-Host "`nSetup complete. Next: powershell -ExecutionPolicy Bypass -File .\start_demo.ps1  (starts everything in Docker)" -ForegroundColor Green
