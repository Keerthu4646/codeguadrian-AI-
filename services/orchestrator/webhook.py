# orchestrator/webhook.py (Phase 10) - HMAC-verified GitHub webhook, now starts a PR-mode scan
import hmac, hashlib, os
from fastapi import BackgroundTasks, FastAPI, Request, HTTPException

from common.metrics import WEBHOOK_EVENTS
from scans import new_scan, run_scan

api = FastAPI()


@api.post('/webhooks/github')
async def github_webhook(req: Request, bg: BackgroundTasks):
    body = await req.body()
    event = req.headers.get('X-GitHub-Event', 'unknown')
    secret = os.environ.get('WEBHOOK_SECRET', '')
    sig = req.headers.get('X-Hub-Signature-256', '')
    expected = 'sha256=' + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not secret or not hmac.compare_digest(sig, expected):
        WEBHOOK_EVENTS.labels(event, 'rejected').inc()
        raise HTTPException(status_code=401, detail='bad signature')
    payload = await req.json()
    if event == 'pull_request' and payload.get('action') in ('opened', 'synchronize', 'reopened'):
        repo = payload['repository'].get('name') or payload['repository']['full_name'].split('/')[-1]
        scan_id = new_scan(repo,
                           payload['pull_request']['head']['sha'], 'pr')
        bg.add_task(run_scan, scan_id)  # return quickly; scan runs in the background
        WEBHOOK_EVENTS.labels(event, 'accepted').inc()
        return {'status': 'accepted', 'scan_id': scan_id}
    WEBHOOK_EVENTS.labels(event, 'ignored').inc()
    return {'status': 'ignored'}
