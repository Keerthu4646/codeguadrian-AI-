# CodeGuardian AI: alerts in Slack

Four parts of the observability stack post to Slack. All of them read the webhook URL from `.env`,
so no secret is stored in a config file.

```
                    alert rules (15 s)          group / dedupe / silence
 Prometheus ───────────────────────────▶ Alertmanager ─────────────────────────┐
   (metrics)                                (19093)                            │
                                                                               │
 Grafana Alerting ── log rules on Elasticsearch + KPI rules on Prometheus ─────┤
   (13000)                                                                     ├──▶  Slack
                                                                               │   (incoming webhook)
 Logstash ── every ERROR / CRITICAL log line (throttled per service) ──────────┤
   (ELK)                                                                       │
 Kibana ── "error logs" rule (optional, KIBANA_SLACK_ALERTS=true) ─────────────┘
```

| Path | Sends | Where it is configured |
|---|---|---|
| **Prometheus → Alertmanager** | Service down, slow PR gate, scan failures, HTTP 5xx, cost per scan, recall, Elasticsearch health/disk/heap, Alertmanager/Grafana down, Slack delivery failing | `observability/prometheus/rules/*.yml`, `observability/alertmanager/` |
| **Grafana** | Error-log burst, CRITICAL log line, log ingestion stopped (Elasticsearch data), validator rejects most findings, gate blocks most PRs (Prometheus data) | `observability/grafana/provisioning/alerting/` |
| **Logstash (ELK)** | Each ERROR/CRITICAL log line, with message, traceback, scan_id, step and buttons to Kibana and Jaeger. Max 1 per service+logger every 5 min; the next message says how many were held back | `observability/logstash/pipeline/logstash.conf`, `observability/logstash/scripts/slack_alert.rb` |
| **Kibana (optional)** | Kibana rule "CodeGuardian - error logs to Slack" (more than 5 errors in 5 min) | `observability/kibana/setup_kibana.py` |

---

## 1. Create the Slack webhook (5 minutes, once)
1. Open https://api.slack.com/apps → **Create New App** → *From scratch* → name `CodeGuardian Alerts`, pick your workspace.
2. Left menu **Incoming Webhooks** → switch **Activate Incoming Webhooks** on.
3. **Add New Webhook to Workspace** → choose the channel (e.g. `#codeguardian-alerts`) → **Allow**.
4. Copy the URL: `https://hooks.slack.com/services/T…/B…/…`. Treat it like a password.

Optional: repeat step 3 for `#codeguardian-critical` and `#codeguardian-logs` to split the alerts over channels.
(A webhook always posts to the channel chosen when it was created.)

## 2. Put it in `.env`
```ini
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/T000/B000/XXXX
# optional, separate channels (empty = use SLACK_WEBHOOK_URL):
SLACK_WEBHOOK_URL_CRITICAL=https://hooks.slack.com/services/T000/B111/YYYY
SLACK_WEBHOOK_URL_LOGS=https://hooks.slack.com/services/T000/B222/ZZZZ
```
`.env` is in `.gitignore`. Then (re)start the containers that read it:
```powershell
docker compose up -d
```
Without `SLACK_WEBHOOK_URL` the stack runs exactly as before: Logstash sends nothing, Alertmanager and Grafana
show the alerts in their UI and log a delivery error.

| Variable | Used by | Default |
|---|---|---|
| `SLACK_WEBHOOK_URL` | everything | (none: Slack off) |
| `SLACK_WEBHOOK_URL_CRITICAL` | Alertmanager + Grafana, `severity=critical` | `SLACK_WEBHOOK_URL` |
| `SLACK_WEBHOOK_URL_LOGS` | Logstash, Grafana log rules, Kibana rule | `SLACK_WEBHOOK_URL` |
| `SLACK_LOG_THROTTLE_SECONDS` | Logstash | 300 |
| `KIBANA_SLACK_ALERTS` | kibana-setup | false |
| `KIBANA_ENCRYPTION_KEY` | Kibana alerting (32+ chars) | demo value |

## 3. Test it
```powershell
. .\demo.ps1
TestSlack                 # all three paths below
TestSlack webhook         # posts straight to each webhook          -> "CodeGuardian AI Slack test"
TestSlack alertmanager    # fires CodeGuardianSlackTest (warning + critical) -> Slack in 10-30 s, RESOLVED ~5 min later
TestSlack logstash        # sends an ERROR log line through Logstash  -> Slack in a few seconds
```
(Same without PowerShell: `docker compose run --rm slack-test [webhook|alertmanager|logstash|resolve]`.)

Grafana: http://localhost:13000 → **Alerting → Contact points** → *Slack - CodeGuardian alerts* → **Test**.

A real alert in the demo: `docker compose stop validator-agent` → after 2 minutes Slack gets
**CodeGuardianServiceDown - validator-agent** (critical, `@channel`), plus a burst of error logs from the orchestrator.
`docker compose start validator-agent` → **RESOLVED**.

---

## 4. How each part works

### Alertmanager (Prometheus alerts)
* `prometheus.yml` → `alerting:` sends firing alerts to `alertmanager:9093`.
* `observability/alertmanager/alertmanager.yml` routes by the `severity` label:

  | severity | Receiver | Wait | Repeat | Resolved message |
  |---|---|---|---|---|
  | critical | slack-critical (`@channel`) | 10 s | 1 h | yes |
  | warning | slack-warning | 30 s | 4 h | yes |
  | info | slack-info | 30 s | 24 h | no |
  | none (`CodeGuardianWatchdog`) | null: never sent | | | |

* Alerts are grouped by `alertname` + `service`: ten failing scans make one message, not ten.
* **Inhibition**: when a service has a critical alert (e.g. it is down), its warnings are not sent.
* Message layout: `observability/alertmanager/templates/slack.tmpl` (colour by severity, summary, description,
  "What to do", buttons to Grafana / Prometheus / Kibana / **Silence**).
* The webhook URL is written to `/tmp/slack/*` at container start and read with `api_url_file`.
* **Silence** an alert: the Silence button in Slack, http://localhost:19093 → *New Silence*, or `Silence <alertname> <hours>`.

### Grafana Alerting
Provisioned at start-up (`observability/grafana/provisioning/alerting/`):
* 3 contact points: *Slack - CodeGuardian alerts*, *… critical*, *… logs (ELK)*.
* Notification policy: `severity=critical` → critical, `source=elk` → logs, everything else → alerts.
* Rules (folder **CodeGuardian AI Alerts**):

  | Rule | Data | Fires when |
  |---|---|---|
  | CodeGuardianErrorLogBurst | Elasticsearch | more than 5 ERROR/CRITICAL lines in 5 min, per service |
  | CodeGuardianCriticalLog | Elasticsearch | any CRITICAL line in 5 min (critical) |
  | CodeGuardianLogIngestionStopped | Elasticsearch | no log lines at all in 15 min (Logstash/ES broken) |
  | CodeGuardianValidatorRejectingMostFindings | Prometheus | validator rejects more than 50% of findings for 15 min |
  | CodeGuardianBlockingMostPRs | Prometheus | gate blocks more than 90% of PRs for 30 min (info) |

* Provisioned items are read-only in the UI; change the YAML and restart Grafana (`docker compose restart grafana`).
* Grafana expands environment variables in provisioning files, so these templates use `.Labels` / `.Values`
  instead of the dollar-sign variables.

### Logstash (ELK)
* `logstash.conf`: lines with `level` ERROR or CRITICAL go through `scripts/slack_alert.rb`, which builds a Slack
  Block Kit message in `[@metadata][slack_payload]` (never stored in Elasticsearch). The `http` output posts it.
* Throttle: one message per *service + logger* every `SLACK_LOG_THROTTLE_SECONDS`; every line is still in Kibana.
* `retry_failed => false`: if Slack is unreachable, Logstash drops the Slack message and keeps writing to Elasticsearch.
* `PIPELINE_WORKERS=1` keeps the throttle exact (one worker is plenty for this log volume).

### Kibana (optional)
Kibana's own rules can post to Slack too, but its **Slack connector needs a Gold (or trial) license**. With
`KIBANA_SLACK_ALERTS=true` in `.env`, `kibana-setup` starts Elasticsearch's free **30-day trial** and creates the
connector *CodeGuardian Slack* and the rule *CodeGuardian - error logs to Slack* (Elasticsearch query, more than 5
ERROR/CRITICAL lines in 5 min). See it in Kibana → ☰ → **Stack Management → Rules**. After the trial the license
falls back to Basic and this rule stops sending; Logstash and Grafana keep working on Basic. Re-run with
`docker compose up kibana-setup` after changing the variable.

### ELK health (Elasticsearch exporter)
`elasticsearch-exporter` turns cluster health, heap and disk into Prometheus metrics, so
**ElasticsearchClusterRed**, **ElasticsearchDiskSpaceLow**, **ElasticsearchHeapHigh** reach Slack through Alertmanager.

---

## 5. Troubleshooting
| Symptom | Check |
|---|---|
| Nothing in Slack | `TestSlack webhook`: HTTP 200 means the URL is good. 403/404 `no_service` = wrong or revoked URL |
| Webhook OK, no Alertmanager message | http://localhost:19090/alerts (is it firing?) → http://localhost:19093 (did it arrive?) → `docker compose logs --tail 50 alertmanager` |
| Changed `.env`, still old URL | `docker compose up -d` (recreates containers that use the variables) |
| No log alerts | `docker compose logs logstash | Select-String slack_alert` should say ENABLED |
| Too many messages | raise `SLACK_LOG_THROTTLE_SECONDS`, raise thresholds in the rule files, or silence in Alertmanager |
| **SlackNotificationsFailing** in Prometheus | Alertmanager cannot post: wrong URL, proxy or no internet |

On Azure, keep the webhook URLs in Key Vault and pass them to the containers as secrets, like the other keys in `.env`.
