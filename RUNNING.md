# How to run CodeGuardian AI (with Prometheus + Grafana monitoring)

Everything runs in Docker: 9 application containers + full observability:
metrics (Prometheus, Grafana, Pushgateway, cAdvisor, Node Exporter), logs (ELK: Elasticsearch, Logstash, Kibana)
and traces (OpenTelemetry + Jaeger), plus one-shot setup containers and a background traffic generator.
How logs and traces work: OBSERVABILITY.md.

## Requirements
* Windows 10/11 with **Docker Desktop** running ("Engine running")
* About 10 GB free disk for the first build and about **6 GB RAM** for Docker
* Python 3.11+ only if you want to run the tests or `evaluation\evaluate.py` on your PC

## 1. Start everything (one command)
```powershell
cd <this folder>\codeguardian-ai
powershell -ExecutionPolicy Bypass -File .\start_demo.ps1
```
It builds the images (first time: several minutes), starts all containers, waits until the
orchestrator answers and opens the API, Grafana and Prometheus in your browser.

The same by hand:
```powershell
copy .env.example .env          # only if you have no .env yet
docker compose up -d --build
docker compose ps
Invoke-RestMethod http://localhost:18000/health
```

| Open | Address |
|---|---|
| Orchestrator API (Swagger) | http://localhost:18000/docs |
| Grafana (admin / admin) | http://localhost:13000 |
| Prometheus | http://localhost:19090 (Status → Targets, Alerts) |
| Alertmanager (alerts → Slack) | http://localhost:19093 (see SLACK.md) |
| Kibana (logs) | http://localhost:15601 (starts 1–2 minutes after the rest) |
| Jaeger (traces) | http://localhost:16686 |
| Elasticsearch | http://localhost:19200 |
| Pushgateway | http://localhost:19091 |
| cAdvisor | http://localhost:18080 |

Host ports avoid 3000, 8000 and 8001 because another application on this PC uses them.
Agents and MCP servers have no host ports: only the orchestrator can reach them (internal ingress).

## 2. Run scans
Load the demo helper commands once per PowerShell window:
```powershell
. .\demo.ps1
Scan seeded_repo pr      # 25 planted defects -> BLOCK
Scan clean_repo pr       # safe code          -> APPROVE
Scan fixture_repo pr     # fake key in tests  -> BLOCK (until memory says it is a false positive)
Report                   # report of the last scan
Trace                    # A2A hops of the last scan
```
Or in Swagger (http://localhost:18000/docs): `POST /scans` with `{"repo": "seeded_repo", "mode": "pr"}`.

Repos are folders under `evaluation\` (mounted read-only into repo-mcp and analysis-mcp).
To scan your own code, copy it to `evaluation\<name>` and run `Scan <name> pr`.

## 3. Tests and evaluation (optional, on your PC)
```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1     # venv, packages, tests (9 passed), evaluation
.venv\Scripts\Activate.ps1
. .\demo.ps1
Evaluate          # scores tools-only vs tools+validator and sends both to Grafana
```

## 4. Stop
```powershell
powershell -ExecutionPolicy Bypass -File .\stop_demo.ps1     # or: docker compose stop
docker compose down -v                                        # also deletes stored data and memory
```

## Troubleshooting
| Problem | Fix |
|---|---|
| `port is already allocated` | Another app uses that port. Change the left number in `ports:` in `docker-compose.yml`. |
| Grafana login fails | `docker compose exec grafana grafana cli admin reset-admin-password admin` |
| A community dashboard is missing | `docker compose logs dashboard-import` (needs internet for grafana.com; 16110 and 1860 have offline copies) |
| cAdvisor fails on Docker Desktop | Everything else still works; remove the `cadvisor` service if needed. |
| A scan returns `failed` / `BLOCK` with an error | An agent or MCP server is down: `docker compose ps`, then `docker compose logs --tail 50 <service>` |
| Code changed | `docker compose up -d --build` |
| Kibana says "Kibana server is not ready yet" | Wait 1–2 minutes; check `docker compose logs --tail 30 kibana` |
| Kibana shows no logs | `docker compose logs --tail 30 logstash` and `docker compose logs kibana-setup`; set time to *Last 15 minutes* |
| Elasticsearch exits (code 137) | Not enough memory: give Docker more RAM, or `docker compose stop kibana logstash elasticsearch` |
| No traces in Jaeger | Service `orchestrator`, operation `scan`, *Find Traces*; run a scan first |

## Azure (Phases 1 and 12)
```bash
az login
bash infra/01_foundation.sh        # edit <chat-model>, <embedding-model>, <version> first
bash infra/02_deploy.sh
```
On Azure, Prometheus can scrape the same `/metrics` endpoints, or use Azure Monitor managed
Prometheus + Azure Managed Grafana and import the same dashboard JSON files.
