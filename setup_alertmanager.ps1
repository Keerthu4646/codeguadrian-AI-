# =====================================================================================
# CodeGuardian AI - Alertmanager + Slack (install / test / status / silence / remove)
#
# Put this file in the codeguardian-ai folder (next to docker-compose.yml), then:
#
#   INSTALL (one webhook for everything):
#     .\setup_alertmanager.ps1 -CriticalWebhook "https://hooks.slack.com/services/..."
#
#   INSTALL (one Slack channel per severity):
#     .\setup_alertmanager.ps1 -CriticalWebhook "<url>" -WarningWebhook "<url>" -InfoWebhook "<url>"
#
#   OTHER ACTIONS:
#     .\setup_alertmanager.ps1 -SendTest                       # test message to Slack
#     .\setup_alertmanager.ps1 -Status                         # what is firing / silenced
#     .\setup_alertmanager.ps1 -Silence CodeGuardianRecallBelowTarget -Minutes 60
#     .\setup_alertmanager.ps1 -Remove                         # uninstall
#
# What it creates:
#   observability/alertmanager/alertmanager.yml        routing, grouping, inhibition, Slack receivers
#   observability/alertmanager/templates/slack.tmpl    Slack message layout
#   observability/alertmanager/secrets/*                Slack webhook URLs (git-ignored)
#   observability/grafana/provisioning/datasources/alertmanager.yml   Alertmanager in Grafana
#   docker-compose.override.yml                         the alertmanager container (port 19093)
#   observability/prometheus/prometheus.yml             + 'alerting:' section and an alertmanager scrape job
# =====================================================================================
param(
  [string]$CriticalWebhook,
  [string]$WarningWebhook,
  [string]$InfoWebhook,
  [switch]$SendTest,
  [switch]$Status,
  [string]$Silence,
  [int]$Minutes = 60,
  [switch]$Remove
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$AM   = "http://localhost:19093"
$PROM = "http://localhost:19090"
$amDir      = "observability\alertmanager"
$secretDir  = "$amDir\secrets"
$promFile   = "observability\prometheus\prometheus.yml"
$gfDsFile   = "observability\grafana\provisioning\datasources\alertmanager.yml"
$override   = "docker-compose.override.yml"

function Write-Ascii([string]$Path, [string]$Text) {
  # ASCII + LF line endings: safe for YAML and Go templates in Linux containers
  [IO.File]::WriteAllText((Join-Path $PWD $Path), ($Text -replace "`r`n", "`n"), [Text.Encoding]::ASCII)
}

function Send-TestAlert {
  $now = (Get-Date).ToUniversalTime()
  $alert = @(@{
    labels      = @{ alertname = "CodeGuardianTestAlert"; severity = "info"; service = "alertmanager" }
    annotations = @{ summary = "Test alert - Slack notifications for CodeGuardian AI are working";
                     description = "Sent by setup_alertmanager.ps1. It resolves by itself in 2 minutes." }
    startsAt    = $now.ToString("o"); endsAt = $now.AddMinutes(2).ToString("o")
  })
  Invoke-RestMethod -Method Post -Uri "$AM/api/v2/alerts" -ContentType "application/json" `
    -Body (ConvertTo-Json -InputObject $alert -Depth 6) | Out-Null
  Write-Host "Test alert sent. Check Slack in about 10-20 seconds (info channel)." -ForegroundColor Green
}

function Show-Status {
  Write-Host "`n--- Prometheus -> Alertmanager connection ---" -ForegroundColor Cyan
  try { (Invoke-RestMethod "$PROM/api/v1/alertmanagers").data.activeAlertmanagers | ForEach-Object { "  connected: $($_.url)" } }
  catch { Write-Host "  Prometheus not reachable at $PROM" -ForegroundColor Red }

  Write-Host "`n--- Alerts in Alertmanager ---" -ForegroundColor Cyan
  try {
    $alerts = Invoke-RestMethod "$AM/api/v2/alerts"; $alerts = @($alerts)
    if ($alerts.Count -eq 0) { "  none (everything healthy)" }
    $alerts | ForEach-Object {
      "  {0,-34} {1,-9} {2,-10} {3}" -f $_.labels.alertname, $_.labels.severity, $_.status.state, $_.annotations.summary
    }
  } catch { Write-Host "  Alertmanager not reachable at $AM" -ForegroundColor Red }

  Write-Host "`n--- Active silences ---" -ForegroundColor Cyan
  try {
    $all = Invoke-RestMethod "$AM/api/v2/silences"; $s = @($all) | Where-Object { $_.status.state -eq "active" }
    if (-not $s) { "  none" }
    $s | ForEach-Object { "  {0}  until {1}  ({2})" -f (($_.matchers | ForEach-Object { "$($_.name)=$($_.value)" }) -join ","), $_.endsAt, $_.comment }
  } catch {}
}

function New-Silence([string]$AlertName, [int]$Mins) {
  $now = (Get-Date).ToUniversalTime()
  $body = @{
    matchers  = @(@{ name = "alertname"; value = $AlertName; isRegex = $false; isEqual = $true })
    startsAt  = $now.ToString("o"); endsAt = $now.AddMinutes($Mins).ToString("o")
    createdBy = $env:USERNAME; comment = "Silenced from setup_alertmanager.ps1"
  }
  $r = Invoke-RestMethod -Method Post -Uri "$AM/api/v2/silences" -ContentType "application/json" `
         -Body (ConvertTo-Json -InputObject $body -Depth 6)
  Write-Host "Silenced '$AlertName' for $Mins minutes (silence id $($r.silenceID))." -ForegroundColor Green
}

# ------------------------------------------------------------------ simple actions
if ($SendTest) { Send-TestAlert; exit 0 }
if ($Status)   { Show-Status; exit 0 }
if ($Silence)  { New-Silence $Silence $Minutes; exit 0 }

if ($Remove) {
  docker compose stop alertmanager; docker compose rm -f alertmanager
  if (Test-Path $override)  { Remove-Item $override -Force }
  if (Test-Path $gfDsFile)  { Remove-Item $gfDsFile -Force }
  if (Test-Path "$promFile.bak") { Copy-Item "$promFile.bak" $promFile -Force; Write-Host "prometheus.yml restored from backup" }
  docker compose restart prometheus grafana | Out-Null
  Write-Host "Alertmanager removed. (Config files kept in $amDir)" -ForegroundColor Green
  exit 0
}

# ------------------------------------------------------------------ install
if (-not (Test-Path "docker-compose.yml")) { throw "Run this from the codeguardian-ai folder (docker-compose.yml not found)." }
if (-not $CriticalWebhook) { throw "Give at least -CriticalWebhook ""https://hooks.slack.com/services/...""" }
if (-not $WarningWebhook) { $WarningWebhook = $CriticalWebhook }
if (-not $InfoWebhook)    { $InfoWebhook    = $WarningWebhook }
foreach ($w in $CriticalWebhook, $WarningWebhook, $InfoWebhook) {
  if ($w -notmatch '^https://hooks\.slack\.com/') { throw "Not a Slack webhook URL: $w" }
}

Write-Host "`n[1/6] Writing Slack webhook secrets (git-ignored)..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force "$secretDir", "$amDir\templates" | Out-Null
Write-Ascii "$secretDir\slack_critical" $CriticalWebhook.Trim()
Write-Ascii "$secretDir\slack_warning"  $WarningWebhook.Trim()
Write-Ascii "$secretDir\slack_info"     $InfoWebhook.Trim()
if (-not (Test-Path .gitignore) -or -not (Select-String -Path .gitignore -SimpleMatch "observability/alertmanager/secrets/" -Quiet)) {
  Add-Content .gitignore "`nobservability/alertmanager/secrets/"
}

Write-Host "[2/6] Writing alertmanager.yml and the Slack message template..." -ForegroundColor Cyan
Write-Ascii "$amDir\alertmanager.yml" @'
# CodeGuardian AI - Alertmanager
# Prometheus evaluates the rules (observability/prometheus/rules/codeguardian-alerts.yml)
# and sends firing alerts here. Alertmanager groups, routes, mutes and notifies Slack.
global:
  resolve_timeout: 5m

templates:
  - /etc/alertmanager/templates/*.tmpl

# ---------------- ROUTING: which alert goes where ----------------
route:
  receiver: slack-warning                 # default
  group_by: ['alertname', 'service']      # one message per alert type and service
  group_wait: 15s                         # wait to collect related alerts into one message
  group_interval: 2m                      # new alerts in an existing group are sent after this
  repeat_interval: 2h                     # remind while still firing
  routes:
    - matchers: ['alertname = "CodeGuardianTestAlert"']
      receiver: slack-info
      group_wait: 5s
    - matchers: ['severity = "critical"']
      receiver: slack-critical
      group_wait: 10s
      repeat_interval: 30m                # critical: remind every 30 minutes
    - matchers: ['severity = "warning"']
      receiver: slack-warning
      repeat_interval: 2h
    - matchers: ['severity = "info"']
      receiver: slack-info
      repeat_interval: 12h                # info: at most twice a day

# ---------------- INHIBITION: avoid alert storms ----------------
# While a service is down, scan failures / 5xx / slow PR gate are symptoms of the same outage,
# so only the critical ServiceDown alert is sent.
inhibit_rules:
  - source_matchers: ['alertname = "CodeGuardianServiceDown"']
    target_matchers: ['severity = "warning"']

# ---------------- RECEIVERS: Slack channels ----------------
receivers:
  - name: slack-critical
    slack_configs:
      - api_url_file: /etc/alertmanager/secrets/slack_critical
        send_resolved: true
        username: 'CodeGuardian AI'
        icon_emoji: ':rotating_light:'
        link_names: true
        color: '{{ template "cg.color" . }}'
        title: '{{ template "cg.title" . }}'
        text: '<!here> {{ template "cg.text" . }}'
        actions: &cg_buttons
          - type: button
            text: 'Grafana KPIs'
            url: 'http://localhost:13000/d/codeguardian-kpis'
          - type: button
            text: 'Kibana logs'
            url: 'http://localhost:15601/app/dashboards#/view/codeguardian-observability-auto'
          - type: button
            text: 'Jaeger traces'
            url: 'http://localhost:16686/search?service=orchestrator'
          - type: button
            text: 'Silence'
            url: '{{ template "cg.silence_url" . }}'

  - name: slack-warning
    slack_configs:
      - api_url_file: /etc/alertmanager/secrets/slack_warning
        send_resolved: true
        username: 'CodeGuardian AI'
        icon_emoji: ':warning:'
        color: '{{ template "cg.color" . }}'
        title: '{{ template "cg.title" . }}'
        text: '{{ template "cg.text" . }}'
        actions: *cg_buttons

  - name: slack-info
    slack_configs:
      - api_url_file: /etc/alertmanager/secrets/slack_info
        send_resolved: true
        username: 'CodeGuardian AI'
        icon_emoji: ':information_source:'
        color: '{{ template "cg.color" . }}'
        title: '{{ template "cg.title" . }}'
        text: '{{ template "cg.text" . }}'
'@

Write-Ascii "$amDir\templates\slack.tmpl" @'
{{/* CodeGuardian AI - Slack message layout */}}

{{ define "cg.color" }}{{ if eq .Status "firing" }}{{ if eq .CommonLabels.severity "critical" }}danger{{ else if eq .CommonLabels.severity "warning" }}warning{{ else }}#439FE0{{ end }}{{ else }}good{{ end }}{{ end }}

{{ define "cg.title" }}{{ if eq .Status "firing" }}:red_circle: FIRING{{ else }}:large_green_circle: RESOLVED{{ end }} [{{ .CommonLabels.severity | toUpper }}] {{ .CommonLabels.alertname }}{{ if gt (len .Alerts.Firing) 1 }} ({{ len .Alerts.Firing }} alerts){{ end }}{{ end }}

{{ define "cg.text" }}{{ range .Alerts }}
*{{ .Annotations.summary }}*
{{ if .Annotations.description }}{{ .Annotations.description }}
{{ end }}{{ if .Labels.service }}- Service: `{{ .Labels.service }}`
{{ end }}{{ if .Labels.app_name }}- App: `{{ .Labels.app_name }}`
{{ end }}{{ if .Labels.prompt_version }}- Prompt version: `{{ .Labels.prompt_version }}`
{{ end }}- Severity: `{{ .Labels.severity }}`
- Started: {{ .StartsAt.Format "2006-01-02 15:04:05 UTC" }}{{ if eq .Status "resolved" }}
- Resolved: {{ .EndsAt.Format "2006-01-02 15:04:05 UTC" }}{{ end }}
{{ end }}{{ end }}

{{ define "cg.silence_url" }}http://localhost:19093/#/silences/new?filter=%7Balertname%3D%22{{ .CommonLabels.alertname }}%22%7D{{ end }}
'@

Write-Host "[3/6] Adding the alertmanager container (docker-compose.override.yml)..." -ForegroundColor Cyan
Write-Ascii $override @'
# Added by setup_alertmanager.ps1 - Docker Compose merges this with docker-compose.yml automatically.
services:
  alertmanager:
    image: prom/alertmanager:v0.28.1
    command:
      - --config.file=/etc/alertmanager/alertmanager.yml
      - --storage.path=/alertmanager
      - --web.external-url=http://localhost:19093
    volumes:
      - ./observability/alertmanager:/etc/alertmanager:ro
      - alertmanager-data:/alertmanager          # keeps silences across restarts
    ports: ["19093:9093"]
    restart: unless-stopped

  prometheus:
    depends_on: [alertmanager]

volumes:
  alertmanager-data:
'@

Write-Host "[4/6] Connecting Prometheus to Alertmanager (backup: prometheus.yml.bak)..." -ForegroundColor Cyan
if (-not (Test-Path "$promFile.bak")) { Copy-Item $promFile "$promFile.bak" }
$p = [IO.File]::ReadAllText((Join-Path $PWD $promFile)) -replace "`r`n", "`n"
if ($p -notmatch '(?m)^alerting:') {
  $p = $p.TrimEnd() + "`n`n# Firing alerts are sent to Alertmanager (added by setup_alertmanager.ps1)`nalerting:`n  alertmanagers:`n    - static_configs:`n        - targets: ['alertmanager:9093']`n"
}
if ($p -notmatch 'job_name:\s*alertmanager') {
  $p = $p -replace '(?m)^scrape_configs:[ \t]*$', "scrape_configs:`n  - job_name: alertmanager            # Alertmanager's own metrics (notifications sent / failed)`n    static_configs:`n      - targets: ['alertmanager:9093']`n"
}
Write-Ascii $promFile $p

Write-Host "[5/6] Adding Alertmanager as a Grafana data source..." -ForegroundColor Cyan
Write-Ascii $gfDsFile @'
apiVersion: 1
datasources:
  - name: Alertmanager              # Grafana > Alerting shows Prometheus alerts and silences
    uid: alertmanager
    type: alertmanager
    access: proxy
    url: http://alertmanager:9093
    jsonData:
      implementation: prometheus
      handleGrafanaManagedAlerts: false
'@

Write-Host "[6/6] Starting Alertmanager, restarting Prometheus and Grafana..." -ForegroundColor Cyan
docker compose up -d alertmanager
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed - is Docker Desktop running?" }
docker compose up -d --force-recreate prometheus grafana | Out-Null

$ready = $false
for ($i = 0; $i -lt 30; $i++) {
  try { Invoke-WebRequest "$AM/-/ready" -UseBasicParsing -TimeoutSec 3 | Out-Null; $ready = $true; break } catch { Start-Sleep 2 }
}
if (-not $ready) {
  Write-Host "Alertmanager did not start. Logs:" -ForegroundColor Red
  docker compose logs --tail 30 alertmanager
  exit 1
}
Start-Sleep 10
Show-Status
Send-TestAlert

Write-Host "`nAlertmanager is running." -ForegroundColor Green
Write-Host "  Alertmanager UI   $AM"
Write-Host "  Prometheus alerts $PROM/alerts"
Write-Host "  Grafana alerting  http://localhost:13000/alerting/groups?dataSource=alertmanager"
Write-Host "Demo: docker compose stop report-agent  -> Slack FIRING after ~2 min;  docker compose start report-agent -> RESOLVED"
