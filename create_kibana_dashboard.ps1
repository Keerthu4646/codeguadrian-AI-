# CodeGuardian AI - creates a full Kibana logs dashboard automatically (Kibana REST API).
# Creates: data view, 4 saved searches, 9 charts, 1 dashboard. Safe to run again (overwrites).
#
#   powershell -ExecutionPolicy Bypass -File .\create_kibana_dashboard.ps1
#   powershell -ExecutionPolicy Bypass -File .\create_kibana_dashboard.ps1 -Kibana http://localhost:15601
param(
  [string]$Kibana = "http://localhost:15601",
  [string]$Elastic = "http://localhost:19200"
)
$ErrorActionPreference = "Stop"
$H  = @{ "kbn-xsrf" = "true" }
$DV = "codeguardian-logs"                       # data view id
$DashId = "codeguardian-observability-auto"

function Send-Json([string]$Method, [string]$Path, $Body) {
  $json = ConvertTo-Json -InputObject $Body -Depth 40 -Compress
  Invoke-RestMethod -Method $Method -Uri "$Kibana$Path" -Headers $H `
    -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($json))
}
function To-J($o) { ConvertTo-Json -InputObject $o -Depth 40 -Compress }

function Save-Object([string]$Type, [string]$Id, $Attributes, $References) {
  $body = @{ attributes = $Attributes; references = @($References) }
  Send-Json "Post" "/api/saved_objects/$Type/$Id`?overwrite=true" $body | Out-Null
  Write-Host ("  {0,-14} {1}" -f $Type, $Attributes.title) -ForegroundColor Green
}

function IndexRef { @{ name = "kibanaSavedObjectMeta.searchSourceJSON.index"; type = "index-pattern"; id = $DV } }
function SearchSource([string]$Query) {
  To-J @{ query = @{ query = $Query; language = "kuery" }; filter = @();
          indexRefName = "kibanaSavedObjectMeta.searchSourceJSON.index" }
}

# ---------- saved search (log table) ----------
function New-Search([string]$Id, [string]$Title, [string]$Query, [string[]]$Columns, [string]$Desc) {
  Save-Object "search" $Id @{
    title = $Title; description = $Desc; columns = @($Columns)
    sort = @(,@("@timestamp", "desc"))
    kibanaSavedObjectMeta = @{ searchSourceJSON = (SearchSource $Query) }
  } @(IndexRef)
}

# ---------- aggregation-based visualization ----------
function New-Vis([string]$Id, [string]$Title, [string]$VisType, $Params, $Aggs, [string]$Query = "") {
  $visState = To-J @{ title = $Title; type = $VisType; params = $Params; aggs = @($Aggs) }
  Save-Object "visualization" $Id @{
    title = $Title; description = ""; version = 1; uiStateJSON = "{}"; visState = $visState
    kibanaSavedObjectMeta = @{ searchSourceJSON = (SearchSource $Query) }
  } @(IndexRef)
}

# aggregations
function Agg-Count { @{ id = "1"; enabled = $true; type = "count"; schema = "metric"; params = @{} } }
function Agg-Unique([string]$Field) { @{ id = "1"; enabled = $true; type = "cardinality"; schema = "metric"; params = @{ field = $Field } } }
function Agg-Terms([string]$Id, [string]$Field, [string]$Schema, [int]$Size = 10) {
  @{ id = $Id; enabled = $true; type = "terms"; schema = $Schema
     params = @{ field = $Field; size = $Size; order = "desc"; orderBy = "1"
                 otherBucket = $false; otherBucketLabel = "Other"; missingBucket = $false; missingBucketLabel = "Missing" } }
}
function Agg-Time([string]$Id) {
  @{ id = $Id; enabled = $true; type = "date_histogram"; schema = "segment"
     params = @{ field = "@timestamp"; useNormalizedEsInterval = $true; interval = "auto"
                 drop_partials = $false; min_doc_count = 1; extended_bounds = @{} } }
}

# chart settings
function Params-Metric([string]$Color = "None") {
  @{ type = "metric"; addTooltip = $true; addLegend = $false
     metric = @{ percentageMode = $false; useRanges = $false; colorSchema = "Green to Red"
                 metricColorMode = $Color; colorsRange = @(@{ from = 0; to = 1 }, @{ from = 1; to = 1000000 })
                 labels = @{ show = $true }; invertColors = $false
                 style = @{ bgFill = "#000"; bgColor = $false; labelColor = $false; subText = ""; fontSize = 48 } } }
}
function Params-Bar([string]$Mode = "stacked", [string]$AxisTitle = "Log lines") {
  @{ type = "histogram"; addTooltip = $true; addLegend = $true; legendPosition = "right"
     times = @(); addTimeMarker = $false; detailedTooltip = $true; isVislibVis = $true
     fittingFunction = "linear"; radiusRatio = 0; labels = @{ show = $false }
     palette = @{ type = "palette"; name = "default" }; grid = @{ categoryLines = $false }
     thresholdLine = @{ show = $false; value = 10; width = 1; style = "full"; color = "#E7664C" }
     categoryAxes = @(@{ id = "CategoryAxis-1"; type = "category"; position = "bottom"; show = $true
                         style = @{}; scale = @{ type = "linear" }; title = @{}
                         labels = @{ show = $true; filter = $true; truncate = 100 } })
     valueAxes = @(@{ id = "ValueAxis-1"; name = "LeftAxis-1"; type = "value"; position = "left"; show = $true
                      style = @{}; scale = @{ type = "linear"; mode = "normal" }; title = @{ text = $AxisTitle }
                      labels = @{ show = $true; rotate = 0; filter = $false; truncate = 100 } })
     seriesParams = @(@{ show = $true; type = "histogram"; mode = $Mode; valueAxis = "ValueAxis-1"
                         data = @{ label = "Count"; id = "1" }; drawLinesBetweenPoints = $true
                         lineWidth = 2; showCircles = $true; interpolate = "linear" }) }
}
function Params-Pie {
  @{ type = "pie"; addTooltip = $true; addLegend = $true; legendDisplay = "show"; legendPosition = "right"
     isDonut = $true; emptySizeRatio = 0.3; nestedLegend = $false; distinctColors = $true
     truncateLegend = $true; maxLegendLines = 1; palette = @{ type = "palette"; name = "default" }
     labels = @{ show = $true; values = $true; last_level = $true; truncate = 100
                 position = "default"; valuesFormat = "percent"; percentDecimals = 1 } }
}
function Params-Table {
  @{ perPage = 10; showPartialRows = $false; showMetricsAtAllLevels = $false; showTotal = $false
     totalFunc = "sum"; percentageCol = ""; autoFitRowToContent = $false; showToolbar = $true }
}

# =====================================================================================
Write-Host "`n[1/5] Waiting for Kibana at $Kibana ..." -ForegroundColor Cyan
$deadline = (Get-Date).AddMinutes(5)
do {
  try { $ok = (Invoke-RestMethod "$Kibana/api/status" -TimeoutSec 5).status.overall.level -eq "available" } catch { $ok = $false }
  if (-not $ok) { Write-Host "." -NoNewline; Start-Sleep 5 }
} until ($ok -or (Get-Date) -gt $deadline)
if (-not $ok) { throw "Kibana is not available at $Kibana. Is the Docker stack running?" }
try { $n = (Invoke-RestMethod "$Elastic/codeguardian-logs-*/_count").count; Write-Host "  Log lines in Elasticsearch: $n" }
catch { Write-Host "  (Could not count logs - continuing)" -ForegroundColor Yellow }

Write-Host "`n[2/5] Data view" -ForegroundColor Cyan
Send-Json "Post" "/api/data_views/data_view" @{ override = $true; data_view = @{
  id = $DV; title = "codeguardian-logs-*"; name = "CodeGuardian logs"; timeFieldName = "@timestamp" } } | Out-Null
Send-Json "Post" "/api/data_views/default" @{ data_view_id = $DV; force = $true } | Out-Null
Write-Host "  data-view      CodeGuardian logs (codeguardian-logs-*)" -ForegroundColor Green

Write-Host "`n[3/5] Saved searches" -ForegroundColor Cyan
New-Search "cg-auto-all"    "CG - All logs"             ""                                              @("service","level","scan_id","step","message") "Every log line from every service"
New-Search "cg-auto-errors" "CG - Errors and warnings"  'level : ("ERROR" or "WARNING" or "CRITICAL")'  @("service","level","scan_id","message")        "Problems only"
New-Search "cg-auto-steps"  "CG - Workflow steps"       "step : *"                                      @("scan_id","step","message","trace_id")       "LangGraph steps of each scan, with duration"
New-Search "cg-auto-a2a"    "CG - A2A calls"            'logger : "a2a" or message : "task received"'   @("service","scan_id","message")               "Agent-to-agent calls"

Write-Host "`n[4/5] Charts" -ForegroundColor Cyan
$errQ = 'level : ("ERROR" or "CRITICAL")'
New-Vis "cg-auto-m-total"    "Total log lines"           "metric"    (Params-Metric)            @(Agg-Count)
New-Vis "cg-auto-m-errors"   "Errors"                    "metric"    (Params-Metric "Labels")   @(Agg-Count) $errQ
New-Vis "cg-auto-m-scans"    "Scans (unique scan_id)"    "metric"    (Params-Metric)            @(Agg-Unique "scan_id")
New-Vis "cg-auto-m-services" "Services sending logs"     "metric"    (Params-Metric)            @(Agg-Unique "service")
New-Vis "cg-auto-volume"     "Log volume over time by level" "histogram" (Params-Bar "stacked") @((Agg-Count), (Agg-Time "2"), (Agg-Terms "3" "level" "group" 5))
New-Vis "cg-auto-by-service" "Logs by service"           "pie"       (Params-Pie)               @((Agg-Count), (Agg-Terms "2" "service" "segment" 12))
New-Vis "cg-auto-err-svc"    "Errors and warnings by service" "histogram" (Params-Bar "stacked" "Problems") @((Agg-Count), (Agg-Terms "2" "service" "segment" 12), (Agg-Terms "3" "level" "group" 3)) 'level : ("ERROR" or "WARNING" or "CRITICAL")'
New-Vis "cg-auto-steps-bar"  "Workflow step events by step" "histogram" (Params-Bar "normal" "Events") @((Agg-Count), (Agg-Terms "2" "step" "segment" 12)) "step : *"
New-Vis "cg-auto-top-scans"  "Top scans by log lines"    "table"     (Params-Table)             @((Agg-Count), (Agg-Terms "2" "scan_id" "bucket" 10)) "scan_id : *"

Write-Host "`n[5/5] Dashboard" -ForegroundColor Cyan
# id, type, x, y, w, h   (grid is 48 columns wide)
$layout = @(
  @("cg-auto-m-total",    "visualization",  0,  0, 12,  7),
  @("cg-auto-m-errors",   "visualization", 12,  0, 12,  7),
  @("cg-auto-m-scans",    "visualization", 24,  0, 12,  7),
  @("cg-auto-m-services", "visualization", 36,  0, 12,  7),
  @("cg-auto-volume",     "visualization",  0,  7, 32, 14),
  @("cg-auto-by-service", "visualization", 32,  7, 16, 14),
  @("cg-auto-err-svc",    "visualization",  0, 21, 24, 14),
  @("cg-auto-steps-bar",  "visualization", 24, 21, 24, 14),
  @("cg-auto-top-scans",  "visualization",  0, 35, 16, 16),
  @("cg-auto-errors",     "search",        16, 35, 32, 16),
  @("cg-auto-steps",      "search",         0, 51, 24, 18),
  @("cg-auto-a2a",        "search",        24, 51, 24, 18),
  @("cg-auto-all",        "search",         0, 69, 48, 20)
)
$panels = @(); $refs = @(); $i = 0
foreach ($p in $layout) {
  $i++; $pid = "p$i"
  $panels += @{ type = $p[1]; panelIndex = $pid; embeddableConfig = @{}; panelRefName = "panel_$pid"
                gridData = @{ x = $p[2]; y = $p[3]; w = $p[4]; h = $p[5]; i = $pid } }
  $refs   += @{ name = "panel_$pid"; type = $p[1]; id = $p[0] }
}
Save-Object "dashboard" $DashId @{
  title = "CodeGuardian AI - Observability Logs"
  description = "Auto-created: KPIs, log volume, errors, workflow steps, A2A calls and raw logs"
  panelsJSON = (To-J $panels)
  optionsJSON = (To-J @{ useMargins = $true; hidePanelTitles = $false; syncColors = $true })
  timeRestore = $true; timeFrom = "now-1h"; timeTo = "now"
  refreshInterval = @{ pause = $false; value = 10000 }
  kibanaSavedObjectMeta = @{ searchSourceJSON = (To-J @{ query = @{ query = ""; language = "kuery" }; filter = @() }) }
} $refs

$url = "$Kibana/app/dashboards#/view/$DashId"
Write-Host "`nDone. Dashboard: $url" -ForegroundColor Green
Start-Process $url
