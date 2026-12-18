"""Background traffic so the dashboards have data: starts real scans of the demo repos
(repo and PR mode) and sends signed GitHub webhooks to the Orchestrator.
Stop it any time with:  docker compose stop loadgen"""
import hashlib
import hmac
import json
import os
import random
import time

import httpx

BASE = os.environ.get('ORCHESTRATOR_URL', 'http://orchestrator:8000')
INTERVAL = float(os.environ.get('LOADGEN_INTERVAL_SECONDS', '15'))
SECRET = os.environ.get('WEBHOOK_SECRET', '')
REPOS = ['seeded_repo', 'clean_repo', 'fixture_repo']


def send_webhook(client: httpx.Client) -> None:
    name = random.choice(REPOS)
    body = json.dumps({'action': 'opened',
                       'repository': {'name': name, 'full_name': f'demo/{name}'},
                       'pull_request': {'head': {'sha': os.urandom(20).hex()}}}).encode()
    sig = 'sha256=' + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    client.post(f'{BASE}/webhooks/github', content=body,
                headers={'X-GitHub-Event': 'pull_request', 'X-Hub-Signature-256': sig,
                         'Content-Type': 'application/json'})


def main() -> None:
    time.sleep(20)                                   # let the services start
    with httpx.Client(timeout=300) as client:
        while True:
            try:
                if SECRET and random.random() < 0.25:
                    send_webhook(client)
                else:
                    client.post(f'{BASE}/scans', json={'repo': random.choice(REPOS),
                                                       'mode': random.choice(['pr', 'pr', 'full'])})
            except Exception as e:
                print('loadgen:', e, flush=True)
            time.sleep(INTERVAL * random.uniform(0.6, 1.4))


if __name__ == '__main__':
    main()
