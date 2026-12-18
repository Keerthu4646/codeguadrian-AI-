#!/usr/bin/env bash
# Phase 12: build and deploy (illustrative). Set RG, ACR, IDENTITY_ID, AOAI_ENDPOINT first.
set -euo pipefail
az acr build -r $ACR -t orchestrator:v1 ./services/orchestrator

az containerapp create -g $RG -n orchestrator --environment cae-codeguardian \
   --image $ACR.azurecr.io/orchestrator:v1 --registry-server $ACR.azurecr.io \
   --user-assigned $IDENTITY_ID --registry-identity $IDENTITY_ID \
   --target-port 8000 --ingress external --min-replicas 1 --max-replicas 5 \
   --env-vars AOAI_ENDPOINT=$AOAI_ENDPOINT CHAT_DEPLOYMENT=chat \
              WEBHOOK_SECRET=secretref:webhook-secret

az acr build -r $ACR -t scanner:v1 ./services/scanner_agent
az containerapp create -g $RG -n scanner-agent --environment cae-codeguardian \
   --image $ACR.azurecr.io/scanner:v1 --registry-server $ACR.azurecr.io \
   --user-assigned $IDENTITY_ID --registry-identity $IDENTITY_ID \
   --target-port 8000 --ingress internal --min-replicas 1
# Repeat for validator, report, report-validator, pr-gate and the MCP servers (internal ingress).
