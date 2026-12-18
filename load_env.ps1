# Load .env into this PowerShell window and fetch the Azure OpenAI key with the Azure CLI.
# Usage (note the dot and space at the start):   . .\load_env.ps1
$envFile = Join-Path $PSScriptRoot ".env"
if (-not (Test-Path $envFile)) { Write-Host ".env not found - copy .env.example to .env first" -ForegroundColor Red; return }

foreach ($line in Get-Content $envFile) {
    $line = $line.Trim()
    if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) { continue }
    $name, $value = $line.Split("=", 2)
    $value = ($value -replace "\s+#.*$", "").Trim()
    if ($value) { Set-Item -Path "Env:$($name.Trim())" -Value $value }
}

if ($env:AOAI_RESOURCE -and $env:AOAI_RESOURCE_GROUP) {
    $key = az cognitiveservices account keys list -g $env:AOAI_RESOURCE_GROUP -n $env:AOAI_RESOURCE --query key1 -o tsv 2>$null
    if ($key) { $env:AOAI_API_KEY = $key; Write-Host "Azure OpenAI key loaded (not shown)." -ForegroundColor Green }
    else { Write-Host "Could not fetch the key - run 'az login' and check AOAI_RESOURCE / AOAI_RESOURCE_GROUP in .env" -ForegroundColor Yellow }
}
if ($env:SEARCH_SERVICE -and $env:AOAI_RESOURCE_GROUP) {
    $skey = az search admin-key show --service-name $env:SEARCH_SERVICE -g $env:AOAI_RESOURCE_GROUP --query primaryKey -o tsv 2>$null
    if ($skey) { $env:SEARCH_API_KEY = $skey; Write-Host "Azure AI Search key loaded (not shown)." -ForegroundColor Green }
}
Write-Host "Endpoint: $env:AOAI_ENDPOINT   Chat: $env:CHAT_DEPLOYMENT   Embed: $env:EMBED_DEPLOYMENT"
