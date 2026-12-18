# CodeGuardian AI - live demo helper commands. Load them into your PowerShell window with:
#   . .\demo.ps1
# Then, for example:  Scan seeded_repo pr   |   Report   |   Trace   |   SuppressFixtureKey
$global:API = "http://localhost:18000"

function Scan([string]$repo = "seeded_repo", [string]$mode = "pr") {
  # Runs a scan (repos: seeded_repo, clean_repo, fixture_repo; modes: pr, full) and shows the result
  $body = @{ repo = $repo; mode = $mode } | ConvertTo-Json
  $r = Invoke-RestMethod -Method Post -Uri "$API/scans" -ContentType "application/json" -Body $body
  $global:ID = $r.scan_id
  $global:TRACE = $r.trace_id
  $r | Select-Object scan_id, repo, mode, status, decision, risk, files_scanned, candidates, findings, rejected, suppressed, duration_seconds, trace_id | Format-List
}

function Report([string]$id = $global:ID) { Invoke-RestMethod "$API/scans/$id/report" }

function Findings([string]$id = $global:ID) {
  (Invoke-RestMethod "$API/scans/$id").validated_findings |
    Select-Object severity, rule_id, file_path, start_line, cwe, title | Format-Table -AutoSize
}

function Trace([string]$id = $global:ID) {
  (Invoke-RestMethod "$API/scans/$id/trace").hops | Format-Table hop, from, to, status, duration_ms, at -AutoSize
}

function TraceLogs([string]$id = $global:ID) {
  docker compose logs orchestrator scanner-agent validator-agent report-agent report-validator pr-gate-agent |
    Select-String $id
}

function SuppressFixtureKey {
  # Records the fake test key in fixture_repo as an accepted false positive (long-term memory)
  $body = @{ repo = "fixture_repo"; title = "Possible hardcoded password: 'not-a-real-secret'";
             file_pattern = "tests/fixtures/*"; reason = "Fake key used only in unit tests";
             decided_by = "Security lead" } | ConvertTo-Json
  Invoke-RestMethod -Method Post -Uri "$API/memory/suppressions" -ContentType "application/json" -Body $body
}

function Memory { Invoke-RestMethod "$API/memory/suppressions" | Format-Table id, repo, file_pattern, decided_by, reason, created_at -AutoSize }

function ResetMemory {
  @(Invoke-RestMethod "$API/memory/suppressions") | ForEach-Object { Invoke-RestMethod -Method Delete "$API/memory/suppressions/$($_.id)" | Out-Null }
  Write-Host "Memory cleared." -ForegroundColor Green
}

function AgentCard([string]$agent = "scanner-agent") {
  docker compose exec orchestrator python -c "import httpx; print(httpx.get('http://${agent}:8000/.well-known/agent.json').text)"
}

function Webhook([string]$repo = "seeded_repo", [switch]$Forged) {
  # Sends a GitHub-style pull_request webhook. The secret is read from the running orchestrator
  # container, so it always matches what the server checks. -Forged sends a wrong signature.
  $secret = (docker compose exec -T orchestrator printenv WEBHOOK_SECRET | Out-String).Trim()
  if (-not $secret) {
    Write-Host "WEBHOOK_SECRET is empty in the orchestrator. Put WEBHOOK_SECRET=<any value> in .env, then: docker compose up -d" -ForegroundColor Red
    return
  }
  $body = (@{ action = "opened"; repository = @{ name = $repo; full_name = "demo/$repo" };
              pull_request = @{ head = @{ sha = "abc123" } } } | ConvertTo-Json -Compress)
  $bytes = [Text.Encoding]::UTF8.GetBytes($body)
  $hmac = New-Object System.Security.Cryptography.HMACSHA256
  $hmac.Key = [Text.Encoding]::UTF8.GetBytes($secret)
  $sig = "sha256=" + (($hmac.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") }) -join "")
  if ($Forged) { $sig = "sha256=forged" }
  try {
    $r = Invoke-RestMethod -Method Post -Uri "$API/webhooks/github" -ContentType "application/json" -Body $bytes `
      -Headers @{ "X-GitHub-Event" = "pull_request"; "X-Hub-Signature-256" = $sig }
    Write-Host "ACCEPTED: $($r | ConvertTo-Json -Compress)" -ForegroundColor Green
  } catch {
    Write-Host "REJECTED: $($_.Exception.Message) $($_.ErrorDetails.Message)" -ForegroundColor Yellow
  }
}

function OpenTrace([string]$traceId = $global:TRACE) {
  # Opens the last scan's distributed trace in Jaeger (orchestrator -> agents -> MCP tools)
  Start-Process "http://localhost:16686/trace/$traceId"
}

function OpenLogs([string]$id = $global:ID) {
  # Opens Kibana Discover filtered to the last scan's log lines (all services)
  $q = [uri]::EscapeDataString("scan_id:`"$id`"")
  Start-Process ("http://localhost:15601/app/discover#/?_g=(time:(from:now-1h,to:now))" +
                 "&_a=(dataSource:(dataViewId:codeguardian-logs,type:dataView),query:(language:kuery,query:'$q'))")
}

function LogCount {
  # How many log lines Elasticsearch holds, per service (straight from the Elasticsearch API)
  $body = '{"size":0,"aggs":{"by_service":{"terms":{"field":"service","size":20}}}}'
  $r = Invoke-RestMethod -Method Post -Uri "http://localhost:19200/codeguardian-logs-*/_search" -ContentType "application/json" -Body $body
  $r.aggregations.by_service.buckets | Format-Table key, doc_count -AutoSize
}

function Evaluate {
  # Scores tools-only and tools+validator on seeded_repo and pushes both to Grafana
  python evaluation\evaluate.py --push http://localhost:19091 --version tools-only
  python evaluation\evaluate.py --api $API --push http://localhost:19091 --version tools+validator
}

function TestSlack([string]$check = "all") {
  # Sends test messages to Slack: all | webhook | alertmanager | logstash | resolve  (SLACK.md)
  docker compose run --rm slack-test python /slack/test_slack.py $check
}

function OpenAlerts {
  # Where alerts live: Alertmanager (Prometheus alerts, silences) and Grafana Alerting (contact points, log rules)
  Start-Process "http://localhost:19093"
  Start-Process "http://localhost:13000/alerting/list"
}

function Silence([string]$alertname, [int]$hours = 2) {
  # Mutes one alert in Slack for some hours, e.g.  Silence CodeGuardianBlockingMostPRs 4
  $now = [DateTime]::UtcNow
  $body = @{ matchers = @(@{ name = "alertname"; value = $alertname; isRegex = $false; isEqual = $true });
             startsAt = $now.ToString("o"); endsAt = $now.AddHours($hours).ToString("o");
             createdBy = $env:USERNAME; comment = "Silenced from demo.ps1" } | ConvertTo-Json -Depth 4
  Invoke-RestMethod -Method Post -Uri "http://localhost:19093/api/v2/silences" -ContentType "application/json" -Body $body
}

Write-Host "Demo commands loaded: Scan, Report, Findings, Trace, TraceLogs, OpenTrace, OpenLogs, LogCount, SuppressFixtureKey, Memory, ResetMemory, AgentCard, Webhook, Evaluate, TestSlack, OpenAlerts, Silence" -ForegroundColor Green
