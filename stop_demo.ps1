# CodeGuardian AI - stop all containers (data is kept). Start again with start_demo.ps1.
Set-Location $PSScriptRoot
docker compose stop
Write-Host "Stopped. Data is kept. 'docker compose down -v' would also delete Prometheus/Grafana data and memory." -ForegroundColor Green
