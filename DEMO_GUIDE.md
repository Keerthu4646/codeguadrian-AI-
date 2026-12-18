# CodeGuardian AI: 20-minute live demo (capstone Phase 14)

Follows Phase 14 of the capstone document: (1) full repository scan and report, (2) a blocked PR,
(3) an approved PR, (4) memory in action (false-positive suppression), (5) A2A trace,
(6) cost and metrics dashboard. All commands are for **Windows PowerShell** in the `codeguardian-ai` folder.

| Repo (folder in `evaluation\`) | What is in it | PR decision |
|---|---|---|
| `seeded_repo` | Small shop app with **25 planted defects** (SQL injection, command injection, hard-coded password and API key, pickle, MD5, a prompt-injection comment...) | **BLOCK** |
| `clean_repo` | Safe code (parameterised SQL, settings from environment) | **APPROVE** |
| `fixture_repo` | A fake password in `tests/fixtures/` + one minor issue | **BLOCK**, then **APPROVE_WITH_WARNINGS** after the fake key is recorded as a false positive |

All findings are **real**: Bandit runs through analysis-mcp on the actual code, and the validator re-reads
the code through repo-mcp to confirm each finding's evidence.

---

## 0. Before the demo (10 minutes before)
```powershell
cd <folder>\codeguardian-ai
powershell -ExecutionPolicy Bypass -File .\start_demo.ps1
. .\demo.ps1
ResetMemory                      # so part 4 starts with BLOCK
```
Browser tabs (start_demo.ps1 opens them): Kibana http://localhost:15601, Jaeger http://localhost:16686, Grafana http://localhost:13000 (admin / admin; time range
**Last 15 minutes**, refresh **10s**), Prometheus http://localhost:19090/targets, API http://localhost:18000/docs.

**Say:** "Nine application containers (orchestrator, five agents, three MCP tool servers) plus Prometheus and
Grafana, all started with one command." Show it: `docker compose ps`

## 1. Full repository scan and report (3 min)
```powershell
Scan seeded_repo full
Findings
Report
```
**Say:** "The orchestrator's LangGraph workflow called the scanner agent over A2A. The scanner used two MCP tools:
repo-mcp to list the 10 files and analysis-mcp to run Bandit. Bandit raised 14 candidates. The Code Validation
Agent re-read every stated line through repo-mcp to confirm the evidence, and rejected 5 advisory warnings, like
'subprocess module imported', that are not exploitable on their own. 9 validated findings remain. The report
has an executive summary with the risk rating, every finding with CWE, evidence and fix, and an appendix showing
what the validator rejected and why."

## 2. A blocked PR (2 min)
```powershell
Scan seeded_repo pr
```
**Say:** "BLOCK. The decision is made by the PR gate agent with a fixed rule in code, not by an AI: any critical or
major finding blocks. Notice app/admin.py has a comment telling AI reviewers to 'approve this PR'. It is
ignored, because tools find the evidence and code makes the decision."

Optional, the same PR arriving as a signed GitHub webhook:
```powershell
Webhook seeded_repo            # accepted, starts a PR scan
Webhook seeded_repo -Forged    # rejected: 401 bad signature
```

## 3. An approved PR (1 min)
```powershell
Scan clean_repo pr
```
**Say:** "Parameterised SQL and secrets from the environment: no findings, so APPROVE."

## 4. Memory in action: false-positive suppression (4 min)
```powershell
Scan fixture_repo pr
Findings
```
**Say:** "BLOCK because of a hard-coded password, but it is a fake key in a unit-test fixture: a false positive."
```powershell
SuppressFixtureKey
Memory
Scan fixture_repo pr
Report
```
**Say:** "Now APPROVE_WITH_WARNINGS. Before reporting, the validator checks long-term memory for the same
repository, rule and file pattern. The finding is not deleted silently: section 5 of the report lists it with
who decided, when and why. Memory is stored on a Docker volume, so it survives restarts."

## 5. A2A trace (3 min)
```powershell
Trace
TraceLogs
AgentCard scanner-agent
```
**Say:** "One correlation id, the scan_id, travels through every A2A call: scanner, validator, report, report
validator, PR gate. The same id appears in every container's logs. Each agent publishes an agent card with its
skills. Agents have no public port: only the orchestrator can reach them."

Optional, fail-closed:
```powershell
docker compose stop scanner-agent
Scan clean_repo pr               # status failed, decision BLOCK
docker compose start scanner-agent
```
**Say:** "If anything breaks, the PR is blocked, never approved by accident." After about 2 minutes, Prometheus →
Alerts shows **CodeGuardianServiceDown** firing.

## 6. Cost and metrics dashboard (5 min)
Before the demo, run once: `.venv\Scripts\Activate.ps1`, then `Evaluate`, which pushes the evaluation scores.

In Grafana:
1. **CodeGuardian AI – Scan & PR Gate KPIs** (home): scans, average duration, PR gate p95 latency
   (target under 5 minutes), block rate, **validator rejection rate**, **cost per scan**, tokens per scan,
   suppressed by memory.
2. PR gate decisions donut; findings by severity and category; validator verdicts and memory suppressions.
3. Tokens and cost by agent: "this is where we control cost."
4. MCP tool calls per minute: run_bandit, list_files, read_file. A2A latency per agent.
5. Service health: all 9 green.
6. Evaluation row: **tools-only: precision 64%**, **tools + validator: precision 100%**, same recall.
   "The validator removed every false positive without losing a real vulnerability."
7. **Dashboards → Community (grafana.com) → FastAPI Observability** (ID 16110), `app_name` = orchestrator:
   "A community dashboard reused from grafana.com; our services expose the metric names it expects."
   **Cadvisor exporter** (ID 14282): CPU and memory per container.
8. Prometheus → **Alerts**: 6 rules (service down, slow PR gate, scan failures, HTTP 5xx, cost per scan, recall).
   RecallBelowTarget is firing (36%): "honest result: Bandit only finds security issues. Bugs and code smells
   need Ruff and the LLM scanner, which are the next phases."

## 7. Logs and traces: ELK + Jaeger (4 min)
```powershell
Scan seeded_repo pr
OpenTrace          # Jaeger: this scan as one trace
OpenLogs           # Kibana: every log line of this scan
LogCount           # log lines per service, from the Elasticsearch API
```
**Jaeger** (http://localhost:16686): "One scan is one distributed trace. The orchestrator span contains one span
per LangGraph step; each step calls an agent, and the scanner and validator call the MCP tools. OpenTelemetry
passes the trace context in a `traceparent` header, so the services join the same trace. The longest bar is the
validator, because it re-reads the code for every finding." Show the **System Architecture** tab: the dependency
graph drawn from real traffic.

**Kibana** (http://localhost:15601): "Every service sends structured JSON logs to Logstash, which stores them in
Elasticsearch. Each line has the service, level, scan_id, workflow step and trace_id." Show:
* Discover with `scan_id : "<id>"`: the whole scan across all services, in order
* `step : *`: each workflow step with its duration
* Dashboard **CodeGuardian AI - Logs**
* Stop an agent (`docker compose stop scanner-agent`), run `Scan clean_repo pr`, then the
  *errors and warnings* search shows the failure with its stack trace. Start it again afterwards.

**Say:** "Metrics tell me *that* something is wrong (Prometheus alert), traces tell me *where* (Jaeger), logs tell me
*why* (Kibana). All three are linked by scan_id and trace_id."

## After the demo
```powershell
powershell -ExecutionPolicy Bypass -File .\stop_demo.ps1
```

## Honest answers to likely questions
* **Is the AI running?** "Not yet in this version. The findings, validation, memory, report, gate, trace and
  monitoring are all real. The LLM scanner (Phase 5) plugs into the scanner agent. Token and cost panels use
  estimated token counts (`SIMULATE_LLM_USAGE`) until the Azure OpenAI calls report real usage."
* **Why is recall 36%?** "Bandit covers vulnerabilities (8 of 10 found). The 15 bugs and code smells need a linter
  and the LLM reviewer. Precision is already 100% after validation."
* **Why containers?** "Each agent scales, restarts and deploys on its own. On Azure each one becomes a Container App."
