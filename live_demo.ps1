# CodeGuardian AI - LIVE DEMO
# Starts all 9 microservices (5 A2A agents, 3 MCP servers, orchestrator) in their own windows,
# then runs the presenter (live_demo.py): press Enter for each act, read the yellow SAY lines aloud.
#
#   powershell -ExecutionPolicy Bypass -File .\live_demo.ps1            # start everything + open the web app
#   powershell -ExecutionPolicy Bypass -File .\live_demo.ps1 -Guided    # same + step-by-step presenter in this window
#   powershell -ExecutionPolicy Bypass -File .\live_demo.ps1 -Cloud     # use the Azure deployment instead
#   powershell -ExecutionPolicy Bypass -File .\live_demo.ps1 -Rehearse  # no pauses, no browser (test run)
#   powershell -ExecutionPolicy Bypass -File .\live_demo.ps1 -Stop      # close the service windows
# Run '. .\load_env.ps1' first (AI key + GitHub settings).
param([switch]$Cloud, [switch]$Rehearse, [switch]$Guided, [switch]$Stop, [switch]$NoStart)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\python.exe'
$demo = Join-Path $root '.live_demo'
$pidFile = Join-Path $demo 'pids.txt'

function Stop-Demo {
  if (Test-Path $pidFile) {
    foreach ($p in Get-Content $pidFile) {
      if ($p) { & taskkill /PID $p /T /F *> $null }      # the window and the python process inside it
    }
    Remove-Item $pidFile -Force
    Write-Host 'Demo services stopped.' -ForegroundColor Green
  } else { Write-Host 'No demo services recorded as running.' }
}

if ($Stop) { Stop-Demo; exit 0 }
if (-not (Test-Path $py)) { Write-Host 'Run setup.ps1 first (.venv missing).' -ForegroundColor Red; exit 1 }
if (-not $env:AOAI_API_KEY -and (Test-Path (Join-Path $root 'load_env.ps1'))) {
  $ErrorActionPreference = 'Continue'
  try { . (Join-Path $root 'load_env.ps1') 2>&1 | Out-Null } catch { }
  $ErrorActionPreference = 'Stop'
}
if (-not $env:AOAI_API_KEY) {
  # no key (resource missing or not signed in): run cleanly with tools only instead of failing every AI call
  foreach ($k in 'AOAI_ENDPOINT', 'AOAI_RESOURCE') { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
}
if ($env:AOAI_API_KEY) { Write-Host "AI: ON ($env:CHAT_DEPLOYMENT on $env:AOAI_ENDPOINT)" -ForegroundColor Green }
else { Write-Host 'AI: OFF - tools only. Run  . .\load_env.ps1  first for the full demo.' -ForegroundColor Yellow }
if ($env:GITHUB_TOKEN -and $env:GITHUB_REPO) { Write-Host "GitHub: $env:GITHUB_REPO (PRs are opened live)" -ForegroundColor Green }
else { Write-Host 'GitHub: not configured - the PR acts run on a local copy instead.' -ForegroundColor Yellow }

$demoArgs = @()
if ($Rehearse) { $demoArgs += '--auto' }

# ------------------------------------------------------------------ cloud: use the Azure deployment
if ($Cloud) {
  $f = Join-Path $root 'deployed_url.txt'
  if (-not (Test-Path $f)) { Write-Host 'deployed_url.txt not found - run infra\deploy.ps1 first.' -ForegroundColor Red; exit 1 }
  $url = ((Get-Content $f | Where-Object { $_ -match '^DEPLOYED_URL=' }) -replace '^DEPLOYED_URL=', '').Trim()
  Write-Host "Using the Azure deployment: $url" -ForegroundColor Cyan
  Start-Process "$url/app"
  if (-not ($Guided -or $Rehearse)) { exit 0 }
  & $py (Join-Path $root 'live_demo.py') --url $url --remote @demoArgs
  exit $LASTEXITCODE
}

# ------------------------------------------------------------------ local: fresh workspace + 9 services
if (-not $NoStart) {
  Stop-Demo
  if (Test-Path $demo) { Remove-Item $demo -Recurse -Force }
  $work = Join-Path $demo 'work'
  New-Item -ItemType Directory -Force -Path $work | Out-Null
  Copy-Item (Join-Path $root 'evaluation\seeded_repo') (Join-Path $work 'shop_app') -Recurse

  # shared settings, inherited by every service window
  $env:WORK_DIR = $work
  $env:ANALYSIS_WORK_DIR = Join-Path $demo 'analysis'
  $env:MEMORY_DB = Join-Path $demo 'memory.db'
  $env:CHECKPOINT_DB = Join-Path $demo 'checkpoints.db'
  $env:REPORTS_DIR = Join-Path $demo 'reports'
  $env:HUMAN_REVIEW = 'on'
  $env:A2A_TOKEN = [guid]::NewGuid().ToString('N')
  $env:PYTHONUNBUFFERED = '1'

  $services = @(
    @{ n = 'repo-mcp';               d = 'mcp_servers\repo_mcp';                 p = 8101; mcp = $true },
    @{ n = 'analysis-mcp';           d = 'mcp_servers\analysis_mcp';             p = 8102; mcp = $true },
    @{ n = 'github-mcp';             d = 'mcp_servers\github_mcp';               p = 8103; mcp = $true },
    @{ n = 'scanner-agent';          d = 'services\scanner_agent';               p = 8201 },
    @{ n = 'validator-agent';        d = 'services\validator_agent';             p = 8202 },
    @{ n = 'report-agent';           d = 'services\report_agent';                p = 8203 },
    @{ n = 'report-validator-agent'; d = 'services\report_validator_agent';      p = 8204 },
    @{ n = 'pr-gate-agent';          d = 'services\pr_gate_agent';               p = 8205 }
  )
  $pids = @()
  foreach ($s in $services) {
    $dir = Join-Path $root $s.d
    if ($s.mcp) { $run = "& '$py' server.py" }
    else { $run = "`$env:A2A_PUBLIC_URL='http://localhost:$($s.p)/'; & '$py' -m uvicorn main:app --port $($s.p)" }
    $cmd = "`$host.UI.RawUI.WindowTitle = 'CodeGuardian - $($s.n) :$($s.p)'; Set-Location '$dir'; `$env:PORT = '$($s.p)'; $run"
    $pids += (Start-Process powershell -ArgumentList '-NoExit', '-Command', $cmd -WindowStyle Minimized -PassThru).Id
    Write-Host ("  started {0,-24} :{1}" -f $s.n, $s.p)
  }

  # the orchestrator reaches agents only over A2A and tools only over MCP
  $env:REPO_MCP_URL = 'http://localhost:8101/mcp'
  $env:ANALYSIS_MCP_URL = 'http://localhost:8102/mcp'
  $env:GITHUB_MCP_URL = 'http://localhost:8103/mcp'
  $env:SCANNER_A2A_URL = 'http://localhost:8201'
  $env:VALIDATOR_A2A_URL = 'http://localhost:8202'
  $env:REPORT_A2A_URL = 'http://localhost:8203'
  $env:REPORT_VALIDATOR_A2A_URL = 'http://localhost:8204'
  $env:PRGATE_A2A_URL = 'http://localhost:8205'
  Start-Sleep -Seconds 3
  $cmd = "`$host.UI.RawUI.WindowTitle = 'CodeGuardian - orchestrator :8010'; Set-Location '$root\services\orchestrator'; & '$py' -m uvicorn main:app --port 8010"
  $pids += (Start-Process powershell -ArgumentList '-NoExit', '-Command', $cmd -WindowStyle Minimized -PassThru).Id
  Write-Host ("  started {0,-24} :{1}" -f 'orchestrator', 8010)
  $pids | Set-Content $pidFile

  Write-Host 'Waiting for the services to come up...' -NoNewline
  $deadline = (Get-Date).AddSeconds(120)
  $ready = $false
  while ((Get-Date) -lt $deadline) {
    try {
      Invoke-RestMethod 'http://localhost:8010/health' -TimeoutSec 3 | Out-Null
      Invoke-RestMethod 'http://localhost:8205/health' -TimeoutSec 3 | Out-Null
      $ready = $true; break
    } catch { Write-Host '.' -NoNewline; Start-Sleep -Seconds 2 }
  }
  Write-Host ''
  if (-not $ready) {
    Write-Host 'Services did not start in 2 minutes. Open the minimized CodeGuardian windows on the taskbar to see the error.' -ForegroundColor Red
    exit 1
  }
  Write-Host 'All services are up. The 9 windows are minimized on the taskbar - open one to show its live log.' -ForegroundColor Green
} else {
  $env:WORK_DIR = Join-Path $demo 'work'
}

if (-not $Rehearse) { Start-Process 'http://localhost:8010/app' }
Write-Host ''
Write-Host '  CodeGuardian AI app:  http://localhost:8010/app' -ForegroundColor Cyan
Write-Host '  API (Swagger):        http://localhost:8010/docs'
Write-Host '  Demo order: Agents -> Scan a repository -> Pull requests (open PR, human review, push fix) -> Security -> Reports -> Memory -> Dashboard'
if ($Guided -or $Rehearse) {
  & $py (Join-Path $root 'live_demo.py') --url 'http://localhost:8010' --work $env:WORK_DIR @demoArgs
}
Write-Host ''
Write-Host 'Services are still running (so you can answer questions). Stop them with:' -ForegroundColor Cyan
Write-Host '  powershell -ExecutionPolicy Bypass -File .\live_demo.ps1 -Stop'
