#!/bin/sh
# Starts the service named by $SERVICE on $PORT (default 8000).
set -e
PORT="${PORT:-8000}"
case "$SERVICE" in
  orchestrator)            cd /app/services/orchestrator ;;
  scanner-agent)           cd /app/services/scanner_agent ;;
  validator-agent)         cd /app/services/validator_agent ;;
  report-agent)            cd /app/services/report_agent ;;
  report-validator-agent)  cd /app/services/report_validator_agent ;;
  pr-gate-agent)           cd /app/services/pr_gate_agent ;;
  repo-mcp)      cd /app/mcp_servers/repo_mcp && exec python server.py ;;
  analysis-mcp)  cd /app/mcp_servers/analysis_mcp && exec python server.py ;;
  github-mcp)    cd /app/mcp_servers/github_mcp && exec python server.py ;;
  *) echo "Unknown SERVICE '$SERVICE'"; exit 1 ;;
esac
exec uvicorn main:app --host 0.0.0.0 --port "$PORT"
