# CodeGuardian AI – Starter Repository

Agentic AI code review, vulnerability scanning and Pull Request security gate on Microsoft Azure.
Layout follows Appendix A of the capstone document. Code files are the **illustrative skeletons**
from the document, placed in their final locations; `TODO` marks what each phase must add.

## Flow
GitHub/User → Orchestrator (LangGraph) → Scanner → Code Validator → Report Generator → Report Validator → PR Gate → Approve/Block

## What is already here
| Path | From document | Status |
|---|---|---|
| `common/models.py` | Section 4.2 Finding schema | Complete |
| `services/pr_gate_agent/policy.py` | Section 4.4 gate policy | Complete (fail-closed) |
| `mcp_servers/repo_mcp/server.py` | Phase 3 | list_files, read_file; TODO others |
| `services/scanner_agent/main.py` | Phases 3, 9 | A2A agent; calls repo-mcp + analysis-mcp (Bandit) over MCP |
| `services/validator_agent/main.py` | Phases 6A, 7 | Evidence check via repo-mcp, advisory-rule filter, memory suppression |
| `services/report_agent/main.py` | Phase 6 | Section 7 report (summary, findings, rejected, suppressed) |
| `services/report_validator_agent/main.py` | Phase 6B | Mechanical report checks; rebuild once, then block |
| `services/pr_gate_agent/main.py` | Phase 10 | A2A wrapper around policy.py |
| `services/orchestrator/memory.py` | Phase 7 | Long-term memory: accepted false positives (Docker volume) |
| `common/metrics.py`, `common/observability.py`, `observability/` | Phase 13 | Metrics (Prometheus/Grafana), logs (ELK), traces (OpenTelemetry/Jaeger) |
| `observability/alertmanager/`, `observability/grafana/provisioning/alerting/`, `observability/logstash/scripts/` | Phase 13 | Slack alerts from Alertmanager, Grafana and ELK (SLACK.md) |
| `services/scanner_agent/agent.py` | Phase 5 | LLM + system prompt (TODO: wire into the scanner agent) |
| `mcp_servers/analysis_mcp/server.py` | Phase 3 | run_bandit working; TODO semgrep, audit, gitleaks, linter |
| `services/orchestrator/graph.py` | Phases 8, 9 | Every step is an A2A call; scan_id trace; fail closed |
| `services/orchestrator/webhook.py` | Phase 10 | HMAC-verified webhook |
| `infra/01_foundation.sh`, `infra/02_deploy.sh` | Phases 1 and 12 | Fill in model names / variables |
| `*/Dockerfile` | Phase 12 shared pattern | Ready |
| `.env.example` | Appendix B | All keys listed |
| `tests/` | Section 8.1 unit + tool tests | 9 passing |

## Quick start (full guide: RUNNING.md · live demo: DEMO_GUIDE.md · what was built: IMPLEMENTED.md)
```powershell
powershell -ExecutionPolicy Bypass -File .\start_demo.ps1     # all containers + monitoring
. .\demo.ps1; Scan seeded_repo pr                              # -> BLOCK
```
API http://localhost:18000/docs · Grafana http://localhost:13000 (admin/admin) · Prometheus http://localhost:19090 ·
Kibana http://localhost:15601 · Jaeger http://localhost:16686 · Alertmanager http://localhost:19093 ·
Observability guide: OBSERVABILITY.md · Slack alerts: SLACK.md

## Phase map
1 Azure foundation · 2 Skeleton · 3 MCP servers · 4 RAG · 5 Scanner agent · 6 Validation agents ·
7 Memory · 8 LangGraph · 9 A2A services · 10 PR gate · 11 Foundry + MAF · 12 Deploy ·
13 Observability & evaluation · 14 Demo

Package APIs evolve: confirm names and parameters against current LangChain, LangGraph, MCP, A2A,
Microsoft Agent Framework and Foundry documentation, and record the versions used.
