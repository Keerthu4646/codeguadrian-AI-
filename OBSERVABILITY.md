# CodeGuardian AI: observability (metrics, logs, traces)

| Pillar | Question it answers | Tools | Open |
|---|---|---|---|
| **Metrics** | *How much / how fast / how often?* (scans, block rate, latency, cost) | Prometheus + Grafana | http://localhost:19090 · http://localhost:13000 |
| **Logs** | *What exactly happened?* (every event, with scan_id and step) | **ELK**: Elasticsearch + Logstash + Kibana | http://localhost:15601 |
| **Traces** | *Where did the time go in this one scan?* (every hop between services) | OpenTelemetry + Jaeger | http://localhost:16686 |

All three are linked by the same ids: the **scan_id** (CodeGuardian's correlation id) and the **trace_id**
(OpenTelemetry). Every log line carries both, and so does every scan result (`trace_id` in `GET /scans/{id}`).

```
            metrics (/metrics, pull every 15 s)        ┌────────────┐      ┌─────────┐
  ┌──────────┐ ───────────────────────────────────────▶│ Prometheus │─────▶│ Grafana │
  │ 9 Code-  │                                         └────────────┘      └─────────┘
  │ Guardian │   JSON log lines (TCP 5000)  ┌──────────┐   ┌───────────────┐   ┌────────┐
  │ services │ ───────────────────────────▶│ Logstash │──▶│ Elasticsearch │──▶│ Kibana │
  │          │                             └──────────┘   └───────────────┘   └────────┘
  │          │   OpenTelemetry spans (OTLP/HTTP 4318)  ┌────────┐
  └──────────┘ ───────────────────────────────────────▶│ Jaeger │   (Grafana also reads Jaeger + Elasticsearch)
                                                        └────────┘
```

---

## 1. Logs with ELK

**How it works**
1. Each service uses Python `logging` as before. `common/observability.py` adds a handler that turns every
   record into one JSON line and sends it over TCP to **Logstash** (in the background: never slows or breaks a scan).
2. **Logstash** (`observability/logstash/pipeline/logstash.conf`) receives on port 5000, adds `project`, and writes to
   **Elasticsearch** index `codeguardian-logs-YYYY.MM.DD`, using the template in `observability/logstash/templates/`.
3. **Kibana** shows them. The `kibana-setup` container creates everything automatically at start-up.

**Fields of a log line**
| Field | Example | Meaning |
|---|---|---|
| `@timestamp` | 2026-12-17T10:42:01.512Z | When |
| `service` | validator-agent | Which container |
| `level` | INFO / WARNING / ERROR | Severity |
| `logger` | orchestrator.graph | Python logger name |
| `message` | scan_id=1dd7… step=scan finished in 492ms | The text |
| `scan_id` | 1dd7c1dfa579 | Which scan (correlation id) |
| `step` | scan, validate_findings, decide_pr ... | Which LangGraph workflow step |
| `trace_id`, `span_id` | 88db1263… | Link to the trace in Jaeger |
| `exception` | Traceback ... | Only on errors |

**What is created in Kibana**
| Object | Name |
|---|---|
| Data view (default) | **CodeGuardian logs** (`codeguardian-logs-*`) |
| Saved search | CodeGuardian - all logs |
| Saved search | CodeGuardian - errors and warnings |
| Saved search | CodeGuardian - workflow steps |
| Saved search | CodeGuardian - A2A calls |
| Dashboard | **CodeGuardian AI - Logs** (the four searches) |

**Using Kibana (beginner)**
1. Open http://localhost:15601 → menu ☰ → **Analytics → Discover**. Data view: *CodeGuardian logs*. Time: *Last 15 minutes*.
2. Type a query (KQL) in the search bar and press Enter:
   | Query | Shows |
   |---|---|
   | `scan_id : "1dd7c1dfa579"` | Everything one scan did, in every service |
   | `service : "validator-agent"` | One service only |
   | `level : "ERROR"` | Errors only |
   | `step : *` | Workflow steps with their duration |
   | `message : "decision=BLOCK"` | Blocked PRs |
   | `logger : "repo-mcp" or logger : "analysis-mcp"` | MCP tool calls |
3. Click a field name on the left (e.g. `service`) → **Visualize** to get a chart in one click.
4. ☰ → **Analytics → Dashboards → CodeGuardian AI - Logs** for the ready-made dashboard.
5. Build your own chart: Dashboards → *Create dashboard* → *Create visualization* → drag `service` onto the chart
   area → *Save*. (Bar chart of log lines per service.)

From PowerShell (`. .\demo.ps1`): `OpenLogs` opens Discover for the last scan; `LogCount` counts log lines per
service straight from the Elasticsearch API.

---

## 2. Traces with OpenTelemetry + Jaeger

**How it works**
* Every service sets up the OpenTelemetry SDK (`setup_observability`) and exports spans to Jaeger over OTLP/HTTP.
* **Automatic spans**: each incoming HTTP request (FastAPI in the orchestrator and agents, ASGI middleware in the MCP
  servers) and each outgoing call (httpx, used by the A2A and MCP clients).
* **Context propagation**: the outgoing call adds a W3C `traceparent` header, the receiving service continues the
  same trace. So one scan = **one trace across all services**.
* **Manual spans**: `scan` (with scan_id, repo, mode, decision), one `step.<name>` per LangGraph step,
  `<agent>.task` per A2A task, `tool.<name>` per MCP tool call (`list_files`, `run_bandit`, `read_file`).

**What one scan looks like**
```
orchestrator: POST /scans
└─ orchestrator: scan                                 (codeguardian.scan_id, repo, mode, decision)
   ├─ step.prepare_repo
   ├─ step.scan
   │  └─ POST ──▶ scanner-agent: POST /a2a/tasks ─ scanner-agent.task
   │                 ├─ POST ──▶ repo-mcp: POST /mcp ─ tool.list_files
   │                 └─ POST ──▶ analysis-mcp: POST /mcp ─ tool.run_bandit
   ├─ step.validate_findings
   │  └─ POST ──▶ validator-agent: POST /a2a/tasks ─ validator-agent.task
   │                 └─ (per finding) POST ──▶ repo-mcp: POST /mcp ─ tool.read_file
   ├─ step.build_report     ──▶ report-agent
   ├─ step.validate_report  ──▶ report-validator
   ├─ step.decide_pr        ──▶ pr-gate-agent
   └─ step.publish
```
(Each MCP tool call shows several `POST /mcp` spans: initialise, call the tool, close: that is the MCP protocol.)

**Using Jaeger (beginner)**
1. Open http://localhost:16686 → **Search**.
2. Service: `orchestrator` → Operation: `scan` → **Find Traces**.
3. Click a trace: the timeline shows every service and how long each step took. The longest bar is the bottleneck
   (usually `step.validate_findings`, because the validator re-reads the code for every finding).
4. Click a span → **Tags** shows `codeguardian.scan_id`, `codeguardian.decision`, HTTP status, etc.
5. Find one scan: *Tags* box → `codeguardian.scan_id=1dd7c1dfa579`.
6. **System Architecture** tab → the service dependency graph, drawn from real traffic.

From PowerShell: `Scan seeded_repo pr` then `OpenTrace` opens that scan's trace.

In **Grafana** (http://localhost:13000 → Explore): choose **Jaeger** to search traces, or **Elasticsearch logs** to
read logs; a `trace_id` in a log line links straight to the trace.

Jaeger stores traces in memory (last 5000), so they reset when the container restarts.

---

## 3. Metrics with Prometheus + Grafana
See `IMPLEMENTED.md` (sections 3–5): every service exposes `/metrics`, Prometheus scrapes them every 15 s,
calculates the Phase 13 KPIs and raises 6 alerts, Grafana shows the KPI dashboard and three community dashboards.

---

## 4. Alerts in Slack
Prometheus (via **Alertmanager**), **Grafana** Alerting and the **ELK** stack (Logstash, optionally Kibana) all post to
Slack. Set `SLACK_WEBHOOK_URL` in `.env`, run `docker compose up -d`, then `. .\demo.ps1; TestSlack`.
Full guide: **SLACK.md**.

---

## 5. Resources and switching parts off
The full stack needs about **6 GB RAM** for Docker (Elasticsearch 1 GB heap, Logstash 512 MB heap, Kibana ~1 GB).
Docker Desktop → Settings → Resources shows the limit.

To save memory, stop the log stack (the services keep working; log lines are simply dropped):
```powershell
docker compose stop kibana logstash elasticsearch
```
Start it again with `docker compose start elasticsearch logstash kibana`.

| Setting (docker-compose.yml, `x-app`) | Effect |
|---|---|
| `LOGSTASH_HOST` | Remove to stop sending logs to Logstash |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Remove to switch tracing off |

Security note: Elasticsearch runs with `xpack.security.enabled=false` (no login) for this local demo only.
On Azure use Elastic Cloud or Azure Monitor (Application Insights) with authentication.
