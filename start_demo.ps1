# CodeGuardian AI - start the whole stack in Docker (9 services + Prometheus + Grafana) and open the pages.
# Run from this folder:  powershell -ExecutionPolicy Bypass -File .\start_demo.ps1
Set-Location $PSScriptRoot

docker info *> $null
# The full stack (with Elasticsearch, Logstash, Kibana) needs about 6 GB RAM for Docker
if ($LASTEXITCODE -ne 0) { Write-Host "Docker Desktop is not running. Start it, wait for 'Engine running', then run this again." -ForegroundColor Red; exit 1 }
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env from .env.example" -ForegroundColor Yellow }
if (-not (Select-String -Path .env -Pattern '^SLACK_WEBHOOK_URL=https://' -Quiet)) {
  Write-Host "Slack alerts are OFF: put SLACK_WEBHOOK_URL=https://hooks.slack.com/services/... in .env (see SLACK.md)." -ForegroundColor Yellow
}

Write-Host "`nBuilding and starting containers (first time: several minutes)..." -ForegroundColor Cyan
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { Write-Host "docker compose failed - see the error above." -ForegroundColor Red; exit 1 }

Write-Host "`nWaiting for the orchestrator..." -ForegroundColor Cyan
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
  try { Invoke-RestMethod http://localhost:18000/health -TimeoutSec 3 | Out-Null; $ok = $true; break } catch { Start-Sleep 3 }
}
docker compose ps
if (-not $ok) { Write-Host "Orchestrator did not answer. Run: docker compose logs --tail 50 orchestrator" -ForegroundColor Red; exit 1 }

Start-Process "http://localhost:18000/docs"
Start-Process "http://localhost:13000"
Start-Process "http://localhost:19090/targets"
Start-Process "http://localhost:16686"
Write-Host "`nKibana takes 1-2 minutes more to start (http://localhost:15601)." -ForegroundColor Yellow
Write-Host "`nReady." -ForegroundColor Green
Write-Host "  API (Swagger)  http://localhost:18000/docs"
Write-Host "  Grafana        http://localhost:13000   (admin / admin)"
Write-Host "  Prometheus     http://localhost:19090"
Write-Host "  Alertmanager   http://localhost:19093   (alerts -> Slack)"
Write-Host "  Kibana (logs)  http://localhost:15601"
Write-Host "  Jaeger (traces) http://localhost:16686"
Write-Host "Demo commands:  . .\demo.ps1   then   Scan seeded_repo pr"
Write-Host "Slack test:     . .\demo.ps1   then   TestSlack"
Write-Host "Stop:           powershell -ExecutionPolicy Bypass -File .\stop_demo.ps1"
