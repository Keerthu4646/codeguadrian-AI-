<# Removes ONLY the CodeGuardian resources whose names end with the suffix (never the resource group).
   powershell -ExecutionPolicy Bypass -File .\infra\teardown.ps1 -ResourceGroup Beulix -Suffix user10
   (Filtering is done in PowerShell: az.cmd on Windows cannot pass JMESPath functions with quotes.) #>
param([string]$ResourceGroup = "Beulix", [string]$Suffix = "user10")
$ErrorActionPreference = "Continue"
function Names($kind) { @(& az @kind -g $ResourceGroup --query "[].name" -o tsv 2>$null) | Where-Object { $_ } }

foreach ($a in (Names @('containerapp', 'list') | Where-Object { $_ -like "cg-*-$Suffix" })) {
  Write-Host "delete container app $a"; az containerapp delete -n $a -g $ResourceGroup --yes -o none
}
foreach ($e in (Names @('containerapp', 'env', 'list') | Where-Object { $_ -eq "cae-cg-$Suffix" })) {
  Write-Host "delete environment $e"; az containerapp env delete -n $e -g $ResourceGroup --yes -o none
}
foreach ($r in (Names @('acr', 'list') | Where-Object { $_ -eq "acrcg$Suffix" })) {
  Write-Host "delete registry $r"; az acr delete -n $r -g $ResourceGroup --yes -o none
}
foreach ($i in (Names @('monitor', 'app-insights', 'component', 'show') | Where-Object { $_ -eq "ai-cg-$Suffix" })) {
  Write-Host "delete app insights $i"; az monitor app-insights component delete --app $i -g $ResourceGroup -o none
}
az monitor app-insights component delete --app "ai-cg-$Suffix" -g $ResourceGroup -o none 2>$null
foreach ($w in (Names @('monitor', 'log-analytics', 'workspace', 'list') | Where-Object { $_ -eq "law-cg-$Suffix" })) {
  Write-Host "delete log analytics $w"; az monitor log-analytics workspace delete -n $w -g $ResourceGroup --yes --force -o none
}
foreach ($s in (Names @('storage', 'account', 'list') | Where-Object { $_ -like "stcg$Suffix*" })) {
  Write-Host "delete storage $s"; az storage account delete -n $s -g $ResourceGroup --yes -o none
}
Write-Host "Done. Resources without '$Suffix' in the name were not touched."
