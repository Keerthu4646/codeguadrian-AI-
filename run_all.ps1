# CodeGuardian AI - run every phase.  powershell -ExecutionPolicy Bypass -File .\run_all.ps1 [-Quick] [-Deploy] [-Only 9,10]
param([switch]$Quick, [switch]$Deploy, [string]$Only = "")
Set-Location $PSScriptRoot
if (-not (Test-Path ".venv\Scripts\python.exe")) { Write-Host "Run setup.ps1 first." -ForegroundColor Red; exit 1 }
. .\.venv\Scripts\Activate.ps1
if (-not (Test-Path ".env")) { Copy-Item .env.example .env }
. .\load_env.ps1
$argsList = @()
if ($Quick) { $argsList += "--quick" }
if ($Deploy) { $argsList += "--deploy" }
if ($Only) { $argsList += @("--only", $Only) }
python run_all.py @argsList
exit $LASTEXITCODE
