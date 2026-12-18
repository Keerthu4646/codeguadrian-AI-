param([switch]$Stop)
$root    = $PSScriptRoot
$py      = Join-Path $root '.venv\Scripts\python.exe'
$state   = Join-Path $root '.local_run'
$pidFile = Join-Path $state 'pids.txt'

function Stop-All {
  if (Test-Path $pidFile) {
    foreach ($p in Get-Content $pidFile) { if ($p) { & taskkill /PID $p /T /F *> $null } }
    Remove-Item $pidFile -Force
    Write-Host 'All CodeGuardian services stopped.' -ForegroundColor Green
  } else { Write-Host 'No services recorded as running.' }
}
if ($Stop) { Stop-All; exit 0 }
if (-not (Test-Path $py)) { Write-Host 'Run setup.ps1 first (.venv missing).' -ForegroundColor Red; exit 1 }

Stop-All
New-Item -ItemType Directory -Force -Path $state | Out-Null
& $py -m pip install --quiet pip-audit

$env:PYTHONPATH        = $root
$env:PYTHONUNBUFFERED  = '1'
$env:WORK_DIR          = Join-Path $root 'evaluation'
$env:ANALYSIS_WORK_DIR = Join-Path $state 'analysis'
$env:MEMORY_FILE       = Join-Path $state 'memory.json'
$env:SIMULATE_LLM_USAGE = 'true'
$env:A2A_TOKEN = [guid]::NewGuid().ToString('N')
$env:REPO_MCP_URL      = 'http://localhost:8101/mcp'
$env:ANALYSIS_MCP_URL  = 'http://localhost:8102/mcp'
$env:GITHUB_MCP_URL    = 'http://localhost:8103/mcp'
$env:SCANNER_A2A_URL   = 'http://localhost:8201'
$env:VALIDATOR_A2A_URL = 'http://localhost:8202'
$env:REPORT_A2A_URL    = 'http://localhost:8203'
$env:REPORT_VALIDATOR_A2A_URL = 'http://localhost:8204'
$env:PRGATE_A2A_URL    = 'http://localhost:8205'

$services = @(
  @{ n='repo-mcp';         d='mcp_servers\repo_mcp';            p=8101; m=9101; mcp=$true },
  @{ n='analysis-mcp';     d='mcp_servers\analysis_mcp';        p=8102; m=9102; mcp=$true },
  @{ n='github-mcp';       d='mcp_servers\github_mcp';          p=8103; m=9103; mcp=$true },
  @{ n='scanner-agent';    d='services\scanner_agent';          p=8201 },
  @{ n='validator-agent';  d='services\validator_agent';        p=8202 },
  @{ n='report-agent';     d='services\report_agent';           p=8203 },
  @{ n='report-validator'; d='services\report_validator_agent'; p=8204 },
  @{ n='pr-gate-agent';    d='services\pr_gate_agent';          p=8205 },
  @{ n='orchestrator';     d='services\orchestrator';           p=8010 }
)
$pids = @()
foreach ($s in $services) {
  $dir = Join-Path $root $s.d
  if ($s.mcp) { $run = "`$env:PORT='$($s.p)'; `$env:METRICS_PORT='$($s.m)'; & '$py' server.py" }
  else        { $run = "`$env:PORT='$($s.p)'; `$env:A2A_PUBLIC_URL='http://localhost:$($s.p)/'; & '$py' -m uvicorn main:app --port $($s.p)" }
  $cmd = "`$host.UI.RawUI.WindowTitle = 'CodeGuardian - $($s.n) :$($s.p)'; Set-Location '$dir'; $run"
  $pids += (Start-Process powershell -ArgumentList '-NoExit','-Command',$cmd -WindowStyle Minimized -PassThru).Id
  Write-Host ("  started {0,-18} :{1}" -f $s.n, $s.p)
  if ($s.n -eq 'github-mcp') { Start-Sleep -Seconds 3 }
}
$pids | Set-Content $pidFile

Write-Host 'Waiting for the orchestrator...' -NoNewline
$ready = $false
for ($i = 0; $i -lt 40; $i++) {
  try { Invoke-RestMethod 'http://localhost:8010/health' -TimeoutSec 3 | Out-Null; $ready = $true; break }
  catch { Write-Host '.' -NoNewline; Start-Sleep -Seconds 3 }
}
Write-Host ''
if (-not $ready) { Write-Host 'Orchestrator did not start. Open its minimized window to see the error.' -ForegroundColor Red; exit 1 }
Write-Host 'All 9 services are up.' -ForegroundColor Green
Write-Host '  Swagger: http://localhost:8010/docs'
Write-Host '  Stop:    .\run_local.ps1 -Stop'
Start-Process 'http://localhost:8010/docs'

