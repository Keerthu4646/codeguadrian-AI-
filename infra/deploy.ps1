<#
CodeGuardian AI - Phase 12: deploy every service to Azure Container Apps (repeatable).

  . .\load_env.ps1
  powershell -ExecutionPolicy Bypass -File .\infra\deploy.ps1 -ResourceGroup Beulix -Suffix user10

Creates (only if missing, all names end with the suffix; nothing else in the resource group is touched):
  Container Registry acrcg<suffix>, Log Analytics law-cg-<suffix>, Application Insights ai-cg-<suffix>,
  Storage account for reports, Container Apps environment cae-cg-<suffix>, and 9 container apps:
  cg-orchestrator-<suffix> (external ingress) + 5 agents and 3 MCP servers (internal ingress only).
The image is built in Azure with ACR Tasks and tagged with the git commit id.

Deviations forced by a Contributor-only role (cannot create role assignments): the registry uses its admin
credentials instead of a managed identity with AcrPull, and secrets are Container Apps secrets instead of
Key Vault references. With Owner/User Access Administrator rights, switch to managed identity + Key Vault.
#>
param(
  [string]$ResourceGroup = "Beulix",
  [string]$Suffix = "user10",
  [string]$Location = "",
  [switch]$SkipBuild,
  [switch]$LocalBuild,
  [switch]$ConfigureWebhook
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
function Step($t) { Write-Host "`n== $t" -ForegroundColor Cyan }
function Invoke-AzChecked { $out = & az @args; if ($LASTEXITCODE -ne 0) { throw "az $($args -join ' ') failed" }; return $out }
# (Helpers must NOT be named "az": PowerShell names are case-insensitive, so a function "Az"
#  would call itself instead of az.cmd.)
# Existence checks: a missing resource is normal, so never let its error stop the script (PowerShell 5.1)
function Invoke-AzQuiet { $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  $out = & az @args 2>$null; $code = $LASTEXITCODE; $ErrorActionPreference = $prev
  if ($code -ne 0) { return $null }; return $out }

if (-not $env:AOAI_ENDPOINT -or -not $env:AOAI_API_KEY) { throw "Run '. .\load_env.ps1' first (AOAI_ENDPOINT / AOAI_API_KEY missing)" }
Write-Host "Resource group $ResourceGroup ..."
if (-not $Location) { $Location = Invoke-AzChecked group show -n $ResourceGroup --query location -o tsv }
Write-Host "Location: $Location"
Step "Checks (about 1 minute)"
$env:AZURE_CORE_ONLY_SHOW_ERRORS = "true"                 # no warnings or prompts from az from here on
Write-Host "  az settings"
& az config set extension.use_dynamic_install=yes_without_prompt extension.dynamic_install_allow_preview=true --only-show-errors | Out-Null
Write-Host "  containerapp extension"
if (-not (Invoke-AzQuiet extension show --name containerapp --query version -o tsv)) {
  & az extension add --name containerapp --allow-preview true --yes --only-show-errors | Out-Null
}
foreach ($ns in "Microsoft.App", "Microsoft.OperationalInsights", "Microsoft.ContainerRegistry", "Microsoft.Insights", "Microsoft.Storage") {
  Write-Host "  provider $ns"
  $state = Invoke-AzQuiet provider show -n $ns --query registrationState -o tsv
  if ($state -ne "Registered") {
    Invoke-AzQuiet provider register -n $ns | Out-Null
    $state = Invoke-AzQuiet provider show -n $ns --query registrationState -o tsv
    if ($state -ne "Registered" -and $state -ne "Registering") {
      throw "Resource provider $ns is not registered and your account cannot register it. Ask your trainer to run: az provider register -n $ns"
    }
  }
}

$acr = "acrcg$Suffix"; $law = "law-cg-$Suffix"; $ai = "ai-cg-$Suffix"; $cae = "cae-cg-$Suffix"
$subHash = (Invoke-AzChecked account show --query id -o tsv).Replace("-", "").Substring(0, 6)
$storage = ("stcg$Suffix$subHash").ToLower().Substring(0, [Math]::Min(24, ("stcg$Suffix$subHash").Length))

Step "Container Registry $acr"
if (-not (Invoke-AzQuiet acr show -n $acr -g $ResourceGroup --query name -o tsv)) {
  Invoke-AzChecked acr create -n $acr -g $ResourceGroup --sku Basic --admin-enabled true -l $Location -o none
}
$acrServer = Invoke-AzChecked acr show -n $acr -g $ResourceGroup --query loginServer -o tsv
$acrUser = Invoke-AzChecked acr credential show -n $acr -g $ResourceGroup --query username -o tsv
$acrPass = Invoke-AzChecked acr credential show -n $acr -g $ResourceGroup --query "passwords[0].value" -o tsv

Step "Knowledge index (RAG) for the image"
if (-not (Test-Path "rag\index_local.json")) { python rag\ingest.py; if ($LASTEXITCODE -ne 0) { throw "rag ingest failed" } }

$tag = $null
if (Get-Command git -ErrorAction SilentlyContinue) { $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  $tag = (git rev-parse --short HEAD 2>$null); $ErrorActionPreference = $prev }
if (-not $tag -or $LASTEXITCODE -ne 0) { $tag = Get-Date -Format "yyyyMMddHHmmss" }
$image = "$acrServer/codeguardian:$tag"
if ($SkipBuild) { $image = "$acrServer/codeguardian:latest" }
elseif ($LocalBuild) {
  Step "Build image $image with local Docker and push"
  docker build -t $image -t "$acrServer/codeguardian:latest" .; if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
  docker login $acrServer -u $acrUser -p $acrPass; if ($LASTEXITCODE -ne 0) { throw "docker login failed" }
  docker push $image; docker push "$acrServer/codeguardian:latest"
} else {
  Step "Build image $image with ACR Tasks (5-10 minutes)"
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  & az acr build -r $acr -g $ResourceGroup -t "codeguardian:$tag" -t "codeguardian:latest" . -o none
  $code = $LASTEXITCODE; $ErrorActionPreference = $prev
  if ($code -ne 0) { throw "ACR Tasks build failed. If the error says tasks are not allowed on this subscription, start Docker Desktop and rerun with -LocalBuild" }
}

Step "Log Analytics, Application Insights, Storage"
if (-not (Invoke-AzQuiet monitor log-analytics workspace show -n $law -g $ResourceGroup --query name -o tsv)) {
  Invoke-AzChecked monitor log-analytics workspace create -n $law -g $ResourceGroup -l $Location -o none
}
$lawId = Invoke-AzChecked monitor log-analytics workspace show -n $law -g $ResourceGroup --query customerId -o tsv
$lawKey = Invoke-AzChecked monitor log-analytics workspace get-shared-keys -n $law -g $ResourceGroup --query primarySharedKey -o tsv
$lawRes = Invoke-AzChecked monitor log-analytics workspace show -n $law -g $ResourceGroup --query id -o tsv
if (-not (Invoke-AzQuiet monitor app-insights component show --app $ai -g $ResourceGroup --query name -o tsv)) {
  Invoke-AzChecked monitor app-insights component create --app $ai -g $ResourceGroup -l $Location --workspace $lawRes -o none
}
$aiConn = Invoke-AzChecked monitor app-insights component show --app $ai -g $ResourceGroup --query connectionString -o tsv
if (-not (Invoke-AzQuiet storage account show -n $storage -g $ResourceGroup --query name -o tsv)) {
  Invoke-AzChecked storage account create -n $storage -g $ResourceGroup -l $Location --sku Standard_LRS --min-tls-version TLS1_2 --allow-blob-public-access false -o none
}
$blobUrl = Invoke-AzChecked storage account show -n $storage -g $ResourceGroup --query primaryEndpoints.blob -o tsv
$blobKey = Invoke-AzChecked storage account keys list -n $storage -g $ResourceGroup --query "[0].value" -o tsv

Step "Container Apps environment $cae"
if (-not (Invoke-AzQuiet containerapp env show -n $cae -g $ResourceGroup --query name -o tsv)) {
  Invoke-AzChecked containerapp env create -n $cae -g $ResourceGroup -l $Location --logs-workspace-id $lawId --logs-workspace-key $lawKey -o none
}

# Secrets (Container Apps secrets; never in the image)
if (-not $env:A2A_TOKEN) { $env:A2A_TOKEN = [Guid]::NewGuid().ToString("N") }
if (-not $env:WEBHOOK_SECRET) { $env:WEBHOOK_SECRET = [Guid]::NewGuid().ToString("N") }
$secrets = @("aoai-key=$($env:AOAI_API_KEY)", "a2a-token=$($env:A2A_TOKEN)", "webhook-secret=$($env:WEBHOOK_SECRET)",
             "blob-key=$blobKey", "appi-conn=$aiConn")
$secretEnv = @("AOAI_API_KEY=secretref:aoai-key", "A2A_TOKEN=secretref:a2a-token", "WEBHOOK_SECRET=secretref:webhook-secret",
               "BLOB_ACCOUNT_KEY=secretref:blob-key", "APPLICATIONINSIGHTS_CONNECTION_STRING=secretref:appi-conn")
if ($env:GITHUB_TOKEN) { $secrets += "github-token=$($env:GITHUB_TOKEN)"; $secretEnv += "GITHUB_TOKEN=secretref:github-token" }
if ($env:COSMOS_KEY) { $secrets += "cosmos-key=$($env:COSMOS_KEY)"; $secretEnv += "COSMOS_KEY=secretref:cosmos-key" }
$common = @("AOAI_ENDPOINT=$($env:AOAI_ENDPOINT)", "CHAT_DEPLOYMENT=$($env:CHAT_DEPLOYMENT)",
            "EMBED_DEPLOYMENT=$($env:EMBED_DEPLOYMENT)", "BLOB_ACCOUNT_URL=$blobUrl", "REPORT_CONTAINER=reports",
            "MAX_FILES=$($env:MAX_FILES)", "MAX_TOKENS_PER_SCAN=$(if ($env:MAX_TOKENS_PER_SCAN) {$env:MAX_TOKENS_PER_SCAN} else {'200000'})")
foreach ($k in "COSMOS_ENDPOINT", "COSMOS_DB", "FOUNDRY_PROJECT_ENDPOINT", "FOUNDRY_AGENT_ID", "GITHUB_API_URL") {
  $v = [Environment]::GetEnvironmentVariable($k); if ($v) { $common += "$k=$v" }
}

function Deploy-App($name, $service, $ingress, $minReplicas, $extraEnv) {
  $envVars = @("SERVICE=$service") + $common + $secretEnv + $extraEnv
  if (Invoke-AzQuiet containerapp show -n $name -g $ResourceGroup --query name -o tsv) {
    Invoke-AzChecked containerapp secret set -n $name -g $ResourceGroup --secrets @secrets -o none
    Invoke-AzChecked containerapp update -n $name -g $ResourceGroup --image $image --set-env-vars @envVars -o none
  } else {
    Invoke-AzChecked containerapp create -n $name -g $ResourceGroup --environment $cae --image $image `
      --registry-server $acrServer --registry-username $acrUser --registry-password $acrPass `
      --target-port 8000 --ingress $ingress --min-replicas $minReplicas --max-replicas 3 `
      --cpu 0.5 --memory 1.0Gi --secrets @secrets --env-vars @envVars -o none
  }
  return (Invoke-AzChecked containerapp show -n $name -g $ResourceGroup --query properties.configuration.ingress.fqdn -o tsv)
}

Step "Internal services: 3 MCP servers + 5 A2A agents"
$fqdn = @{}
foreach ($svc in "repo-mcp", "analysis-mcp", "github-mcp", "scanner-agent", "validator-agent", "report-agent",
                 "report-validator-agent", "pr-gate-agent") {
  $name = "cg-$($svc.Replace('report-validator-agent','rv-agent'))-$Suffix"
  Write-Host "  $name"
  $fqdn[$svc] = Deploy-App $name $svc "internal" 0 @()
  if ($svc -like "*-agent") {   # the agent card must advertise the real internal URL
    Invoke-AzChecked containerapp update -n $name -g $ResourceGroup --set-env-vars "A2A_PUBLIC_URL=https://$($fqdn[$svc])/" -o none
  }
}

Step "Orchestrator (external ingress)"
$orchName = "cg-orchestrator-$Suffix"
$urls = @("REPO_MCP_URL=https://$($fqdn['repo-mcp'])/mcp", "ANALYSIS_MCP_URL=https://$($fqdn['analysis-mcp'])/mcp",
          "GITHUB_MCP_URL=https://$($fqdn['github-mcp'])/mcp",
          "SCANNER_A2A_URL=https://$($fqdn['scanner-agent'])", "VALIDATOR_A2A_URL=https://$($fqdn['validator-agent'])",
          "REPORT_A2A_URL=https://$($fqdn['report-agent'])", "REPORT_VALIDATOR_A2A_URL=https://$($fqdn['report-validator-agent'])",
          "PRGATE_A2A_URL=https://$($fqdn['pr-gate-agent'])", "WORK_DIR=/app/evaluation")
$orchFqdn = Deploy-App $orchName "orchestrator" "external" 1 $urls
Invoke-AzChecked containerapp update -n $orchName -g $ResourceGroup --set-env-vars "PUBLIC_BASE_URL=https://$orchFqdn" -o none

Step "Smoke test"
Start-Sleep -Seconds 20
$health = Invoke-RestMethod "https://$orchFqdn/health" -TimeoutSec 120
Write-Host "Health: $($health.status)"

Step "Cost control: monthly budget alert on the resource group (needs permission; skipped if refused)"
$start = (Get-Date -Day 1).ToString("yyyy-MM-dd"); $end = (Get-Date -Day 1).AddYears(1).ToString("yyyy-MM-dd")
$budget = Invoke-AzQuiet consumption budget create --budget-name "cg-$Suffix-budget" -g $ResourceGroup --amount 50 --category cost `
  --time-grain monthly --start-date $start --end-date $end -o tsv
if ($null -eq $budget) { Write-Host "  (budget not created - ask your trainer to add a budget alert)" -ForegroundColor Yellow }

if ($ConfigureWebhook -and $env:GITHUB_TOKEN -and $env:GITHUB_REPO) {
  Step "GitHub webhook on $($env:GITHUB_REPO)"
  $body = @{ name = "web"; active = $true; events = @("pull_request");
             config = @{ url = "https://$orchFqdn/webhooks/github"; content_type = "json"; secret = $env:WEBHOOK_SECRET } } | ConvertTo-Json -Depth 4
  Invoke-RestMethod -Method Post -Uri "https://api.github.com/repos/$($env:GITHUB_REPO)/hooks" -Body $body `
    -Headers @{ Authorization = "Bearer $($env:GITHUB_TOKEN)"; Accept = "application/vnd.github+json" } | Out-Null
  Write-Host "  webhook created"
}

Write-Host "`nDeployed image $image" -ForegroundColor Green
Write-Host "Orchestrator:  https://$orchFqdn   (API docs: https://$orchFqdn/docs, dashboard: https://$orchFqdn/dashboard)"
Write-Host "Webhook URL:   https://$orchFqdn/webhooks/github"
Write-Host "Webhook secret: stored as a Container Apps secret (same value as WEBHOOK_SECRET in this window)"
Write-Host "Logs: Azure portal > $law > Logs, or Application Insights $ai"
"DEPLOYED_URL=https://$orchFqdn" | Out-File -Encoding utf8 (Join-Path $root "deployed_url.txt")
