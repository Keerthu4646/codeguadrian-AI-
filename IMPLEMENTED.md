# What was implemented: observability (Phase 13), in plain words

Metrics: **Prometheus + Grafana** · Logs: **ELK (Elasticsearch, Logstash, Kibana)** · Traces: **OpenTelemetry + Jaeger**.
Details of logs and traces: `OBSERVABILITY.md`.

## 1. The big picture
CodeGuardian AI reviews code and decides whether a pull request (PR) is safe to merge. Monitoring shows, live:
how many scans run and how long they take, how often PRs are blocked, how many problems are found and how
serious they are, how many findings the validator rejects, the AI token cost, and whether every service is up.

| Tool | Job |
|---|---|
| **The 9 services** | Count what they do and show the numbers on a `/metrics` page |
| **Prometheus** | Reads every `/metrics` page every 15 seconds, stores the numbers, checks alert rules |
| **Grafana** | Draws the stored numbers as dashboards |

## 2. How one scan flows (all steps are real)
1. A request arrives: `POST /scans` (Swagger, PowerShell) or a signed GitHub webhook.
2. **Orchestrator** (LangGraph) runs the workflow; every step is an **A2A** call carrying the scan_id.
3. **Scanner agent** → **repo-mcp** `list_files` + **analysis-mcp** `run_bandit` (MCP tool calls).
4. **Code Validation Agent** → re-reads each finding's lines through **repo-mcp** `read_file`; rejects findings
   whose evidence is not in the code and advisory-only warnings; applies **memory** (accepted false positives).
5. **Report agent** writes the section 7 report (summary, findings, rejected, suppressed).
6. **Report Validation Agent** checks it (counts add up, locations valid, evidence present, CWE format);
   a wrong report is rebuilt once, then the PR is blocked.
7. **PR gate agent** applies `policy.py`: critical/major → BLOCK, only minor/info → APPROVE_WITH_WARNINGS,
   nothing → APPROVE, any failure → BLOCK (fail closed).

## 3. Containers and where the images come from
**Built from your code** (base image `python:3.11-slim` from Docker Hub + your code + libraries):
orchestrator, scanner-agent, validator-agent, report-agent, report-validator, pr-gate-agent,
repo-mcp, analysis-mcp, github-mcp, and the helper `loadgen` (background scans for the charts).

**Downloaded ready-made:**

| Container | Image | From | Job |
|---|---|---|---|
| prometheus | `prom/prometheus:v3.5.0` | Docker Hub | Collects metrics, evaluates alerts |
| grafana | `grafana/grafana:12.1.0` | Docker Hub | Dashboards |
| pushgateway | `prom/pushgateway:v1.11.1` | Docker Hub | Holds evaluation scores pushed by evaluate.py |
| node-exporter | `prom/node-exporter:v1.9.1` | Docker Hub | Host CPU / RAM / disk |
| cadvisor | `gcr.io/cadvisor/cadvisor:v0.49.1` | Google Container Registry | CPU / memory / network per container |
| dashboard-import | `python:3.11-slim` | Docker Hub | Runs once: downloads the community dashboards |
| elasticsearch | `elasticsearch:8.17.0` | Docker Hub (official) | Stores and searches the logs |
| logstash | `logstash:8.17.0` | Docker Hub (official) | Receives JSON logs (TCP 5000), writes to Elasticsearch |
| kibana | `kibana:8.17.0` | Docker Hub (official) | Log search and log dashboards |
| kibana-setup | `python:3.11-slim` | Docker Hub | Runs once: creates the data view, saved searches, dashboard |
| jaeger | `jaegertracing/all-in-one:1.62.0` | Docker Hub | Receives OpenTelemetry traces, trace UI |

## 4. Dashboards
| grafana.com ID | Dashboard | Shows |
|---|---|---|
| **16110** | FastAPI Observability | Requests/s, 2xx/5xx %, latency per service (pick a service in `app_name`) |
| **14282** | Cadvisor exporter | CPU, memory, network per container |
| **1860** | Node Exporter Full | The Docker host |
| (this repo) | **CodeGuardian AI – Scan & PR Gate KPIs** | The Phase 13 numbers no community dashboard has |

The services expose exactly the metric names dashboard 16110 expects, so it works without changes.
`dashboard-import` downloads 16110, 14282 and 1860 from grafana.com at start-up (offline copies of 16110 and 1860
are in `observability/grafana/dashboard-import/vendor/`).

## 5. Metrics
| Metric | Meaning | Recorded by |
|---|---|---|
| `fastapi_requests_total`, `fastapi_responses_total`, `fastapi_requests_duration_seconds` ... | HTTP traffic | every FastAPI service |
| `codeguardian_scans_total{mode,outcome}`, `codeguardian_scan_duration_seconds` | Scans and duration (PR mode = PR gate latency) | orchestrator |
| `codeguardian_gate_decisions_total{decision}` | APPROVE / APPROVE_WITH_WARNINGS / BLOCK | orchestrator |
| `codeguardian_findings_total{severity,category}` | Validated findings | orchestrator |
| `codeguardian_validator_verdicts_total{verdict}` | Accepted / rejected findings | validator-agent |
| `codeguardian_findings_suppressed_total` | Hidden by memory | validator-agent |
| `codeguardian_report_validation_total{result}` | Report approved / rejected | report-validator |
| `codeguardian_llm_tokens_total`, `codeguardian_llm_cost_usd_total` | Tokens and cost per agent | agents (`record_llm_usage`) |
| `codeguardian_a2a_calls_total`, `codeguardian_a2a_call_duration_seconds` | A2A calls | orchestrator |
| `codeguardian_tool_calls_total`, `codeguardian_tool_call_duration_seconds` | MCP tool calls (run_bandit, list_files, read_file) | MCP servers |
| `codeguardian_webhook_events_total` | Webhooks accepted / rejected | orchestrator |
| `codeguardian_eval_precision / recall / f1 / vulnerability_recall` | Evaluation scores per version | `evaluate.py --push` |

**Alerts (Prometheus → Alerts):** service down 2 min · PR gate p95 over 5 min · more than 10% scans fail ·
more than 5% HTTP 5xx · cost per scan over $1 · recall under 80%; plus Alertmanager/Grafana/Elasticsearch health.
All of them reach **Slack** through Alertmanager; Grafana log/KPI rules and Logstash error-log alerts post to Slack too
(see `SLACK.md`).

## 6. Files added or changed
| Area | Files |
|---|---|
| Metrics library | `common/metrics.py` (new) |
| A2A + trace | `common/a2a.py` (new), `common/agent_stub.py` (new: agent shell, MCP client) |
| Agents | `services/*/main.py`: were stubs (health + card only), now real A2A agents |
| Orchestrator | `graph.py` (A2A calls), `scans.py` (new), `memory.py` (new), `main.py` (report, trace, memory, scan list), `webhook.py` (starts PR scans) |
| MCP servers | `/metrics` on port 9100, tool call counters, stateless HTTP (no log noise) |
| Evaluation | `evaluate.py`: `--api` (score the full pipeline), `--push` (send to Grafana) |
| Demo repos | `evaluation/clean_repo`, `evaluation/fixture_repo` (new) |
| Containers | all Dockerfiles build from the repo root (so `common/` is included); `docker-compose.yml` with monitoring; `.dockerignore` |
| Monitoring | `observability/prometheus/` (scrape config, 6 KPI rules, 6 alerts), `observability/grafana/` (data source, dashboards, importer), `observability/loadgen/` |
| Logs + traces | `common/observability.py` (new): JSON log handler → Logstash, OpenTelemetry setup, spans per step / task / tool |
| ELK + Jaeger | `observability/logstash/` (pipeline, index template), `observability/kibana/setup_kibana.py`, Grafana Jaeger + Elasticsearch data sources |
| Windows scripts | `start_demo.ps1` (now starts the Docker stack), `stop_demo.ps1`, `demo.ps1` (demo commands, incl. OpenTrace, OpenLogs, LogCount) |
| Tests | `tests/test_pipeline.py` (3 new) → 9 passing |
| Docs | `RUNNING.md`, `DEMO_GUIDE.md`, `OBSERVABILITY.md`, this file, README status table |

## 7. Measured results (seeded_repo, 25 planted defects)
| Version | Findings | Precision | Recall | Vulnerabilities found |
|---|---|---|---|---|
| tools-only (Bandit) | 14 | 64% | 36% | 8 / 10 |
| tools + Code Validation Agent | 9 | **100%** | 36% | 8 / 10 |

## 8. What is still simulated
No LLM is called yet (Phases 4–5 RAG + LLM scanner). The token and cost panels use **estimated** token counts
(`SIMULATE_LLM_USAGE: "true"` in `docker-compose.yml`). When the Azure OpenAI calls are wired in, set it to
`"false"` and call `record_llm_usage(agent, prompt_tokens, completion_tokens)` after each LLM call; set
`LLM_PRICE_PROMPT_PER_1K` / `LLM_PRICE_COMPLETION_PER_1K` to the real model prices.
