"""CodeGuardian AI - check every Slack path end to end (standard library only).

Run inside the Docker network (it reaches alertmanager:9093 and logstash:5000):
    docker compose run --rm slack-test                 # all checks
    docker compose run --rm slack-test webhook         # only: post straight to the webhook(s)
    docker compose run --rm slack-test alertmanager    # only: fire a test alert through Alertmanager
    docker compose run --rm slack-test logstash        # only: send an ERROR log line through Logstash (ELK)
    docker compose run --rm slack-test resolve         # resolve the Alertmanager test alerts now

Grafana: Alerting -> Contact points -> "Slack - CodeGuardian alerts" -> Test (button in the UI).
"""
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

ALERTMANAGER = os.environ.get('ALERTMANAGER_URL', 'http://alertmanager:9093').rstrip('/')
LOGSTASH = (os.environ.get('LOGSTASH_HOST', 'logstash'), int(os.environ.get('LOGSTASH_PORT', '5000')))
HOOKS = {name: os.environ.get(var, '').strip() for name, var in
         (('default', 'SLACK_WEBHOOK_URL'), ('critical', 'SLACK_WEBHOOK_URL_CRITICAL'), ('logs', 'SLACK_WEBHOOK_URL_LOGS'))}


def configured(url: str) -> bool:
    return url.startswith('http') and 'NOT_CONFIGURED' not in url


def post(url: str, body) -> tuple[int, str]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method='POST',
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read().decode(errors='replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors='replace')


def check_webhook() -> bool:
    ok = True
    seen = set()
    for name, url in HOOKS.items():
        if not configured(url):
            print(f'[webhook:{name}] NOT SET - put SLACK_WEBHOOK_URL=https://hooks.slack.com/services/... in .env')
            ok = False
            continue
        if url in seen:
            print(f'[webhook:{name}] same URL as above (one channel for everything)')
            continue
        seen.add(url)
        status, text = post(url, {'text': f':white_check_mark: CodeGuardian AI Slack test ({name} webhook) - '
                                          f'{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} UTC'})
        print(f'[webhook:{name}] HTTP {status} {text[:100]}')
        ok &= status == 200
    return ok


def _test_alerts(ends_at: datetime) -> list[dict]:
    now = datetime.now(timezone.utc)
    return [{
        'labels': {'alertname': 'CodeGuardianSlackTest', 'severity': sev, 'service': f'slack-test-{sev}',   # different services: no inhibition
                   'project': 'codeguardian-ai'},
        'annotations': {'summary': f'Test alert ({sev}) - Slack integration works',
                        'description': 'Sent by observability/slack/test_slack.py. Resolves by itself in 2 minutes.',
                        'runbook': 'Nothing to do: this is a test.'},
        'startsAt': now.isoformat(), 'endsAt': ends_at.isoformat(),
        'generatorURL': 'http://localhost:19090/alerts'} for sev in ('warning', 'critical')]


def check_alertmanager(resolve: bool = False) -> bool:
    ends = datetime.now(timezone.utc) + (timedelta(seconds=1) if resolve else timedelta(minutes=2))
    try:
        status, text = post(f'{ALERTMANAGER}/api/v2/alerts', _test_alerts(ends))
    except OSError as e:
        print(f'[alertmanager] cannot reach {ALERTMANAGER}: {e}  (docker compose up -d alertmanager)')
        return False
    what = 'resolved' if resolve else 'fired (warning + critical)'
    print(f'[alertmanager] HTTP {status} - test alerts {what}. Slack message in ~10-30 s; '
          f'"resolved" message ~5 min later. UI: http://localhost:19093')
    return status == 200


def check_logstash() -> bool:
    doc = {'@timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
           'level': 'ERROR', 'service': 'slack-test', 'logger': f'slack-test.{int(time.time())}',
           'message': 'Test ERROR log line - Logstash -> Slack integration works (sent by test_slack.py)',
           'exception': 'Traceback (most recent call last):\n  File "test_slack.py", line 1\nRuntimeError: test only'}
    try:
        with socket.create_connection(LOGSTASH, timeout=5) as s:
            s.sendall((json.dumps(doc) + '\n').encode())
    except OSError as e:
        print(f'[logstash] cannot reach {LOGSTASH[0]}:{LOGSTASH[1]}: {e}  (docker compose up -d logstash)')
        return False
    print('[logstash] ERROR log line sent. Slack message in a few seconds (Kibana: service : "slack-test").')
    return True


def main() -> None:
    what = sys.argv[1] if len(sys.argv) > 1 else 'all'
    checks = {'webhook': check_webhook, 'alertmanager': check_alertmanager, 'logstash': check_logstash,
              'resolve': lambda: check_alertmanager(resolve=True)}
    if what == 'all':
        results = [checks[n]() for n in ('webhook', 'alertmanager', 'logstash')]
    elif what in checks:
        results = [checks[what]()]
    else:
        sys.exit(f'unknown check {what!r}: use one of all, {", ".join(checks)}')
    print('\nGrafana: http://localhost:13000/alerting/notifications -> contact point -> Test')
    sys.exit(0 if all(results) else 1)


if __name__ == '__main__':
    main()
