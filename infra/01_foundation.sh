#!/usr/bin/env bash
# Phase 1: Azure foundation (illustrative)
set -euo pipefail
RG=rg-codeguardian-dev ; LOC=centralindia ; SUF=$RANDOM
az group create -n $RG -l $LOC
az acr create -g $RG -n acrcodeguard$SUF --sku Basic
az monitor log-analytics workspace create -g $RG -n law-codeguardian
az containerapp env create -g $RG -n cae-codeguardian -l $LOC

# Azure OpenAI resource and deployments (model names and versions per your quota)
az cognitiveservices account create -g $RG -n aoai-codeguard$SUF \
   --kind OpenAI --sku S0 -l $LOC --custom-domain aoai-codeguard$SUF
az cognitiveservices account deployment create -g $RG -n aoai-codeguard$SUF \
   --deployment-name chat --model-name <chat-model> --model-version <version> \
   --model-format OpenAI --sku-name Standard --sku-capacity 30
az cognitiveservices account deployment create -g $RG -n aoai-codeguard$SUF \
   --deployment-name embed --model-name <embedding-model> --model-version <version> \
   --model-format OpenAI --sku-name Standard --sku-capacity 30

az search service create -g $RG -n srch-codeguard$SUF --sku basic
az cosmosdb create -g $RG -n cosmos-codeguard$SUF
az storage account create -g $RG -n stcodeguard$SUF --sku Standard_LRS
az keyvault create -g $RG -n kv-codeguard$SUF
az identity create -g $RG -n id-codeguard
# Then grant roles: Cognitive Services OpenAI User, Search Index Data Contributor,
# Cosmos DB data contributor, Storage Blob Data Contributor, Key Vault Secrets User, AcrPull
