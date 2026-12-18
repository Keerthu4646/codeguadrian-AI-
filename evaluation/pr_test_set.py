"""Phase 10 / section 8.2: run the 10-PR test set through the real PR-gate flow.

For each case a commit is made on a local git repository, the PR is registered with a GitHub stand-in
(evaluation/mock_github.py) and the orchestrator handles it exactly as for GitHub: signed webhook (PR01),
fetch PR + changed files, check in progress, clone at the head commit, scan only the changed files,
gate decision, commit status / check and review posted. Results: evaluation/pr_results.json
Usage:  python evaluation\\pr_test_set.py
"""
import hashlib
import hmac
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE / 'pr_cases'))
from cases import CASES          # noqa: E402

REPO = 'codeguardian-demo/shop'


def git(*args, cwd):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, 'GIT_AUTHOR_NAME': 'dev', 'GIT_AUTHOR_EMAIL': 'dev@example.com',
                        'GIT_COMMITTER_NAME': 'dev', 'GIT_COMMITTER_EMAIL': 'dev@example.com'})
    return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=cwd, capture_output=True, text=True).stdout.strip()


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


def main():
    import uvicorn
    import mock_github
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(mock_github.app, host='127.0.0.1', port=port, log_level='error'))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    work = Path(tempfile.mkdtemp(prefix='cg-prset-'))
    os.environ.update({'GITHUB_API_URL': f'http://127.0.0.1:{port}', 'GITHUB_TOKEN': 'mock-token',
                       'ALLOW_LOCAL_CLONE': '1', 'WORK_DIR': str(work / 'clones'),
                       'WEBHOOK_SECRET': os.environ.get('WEBHOOK_SECRET') or 'pr-test-set-secret',
                       'HUMAN_REVIEW': 'off',
                       'MEMORY_DB': os.environ.get('PRSET_MEMORY_DB', str(work / 'memory.db')),
                       'CHECKPOINT_DB': str(work / 'checkpoints.db'), 'REPORTS_DIR': str(work / 'reports')})
    os.environ.pop('GITHUB_APP_ID', None)
    sys.path.insert(0, str(ROOT / 'services' / 'orchestrator'))
    from common.orchestrator import load
    orch = load()
    from fastapi.testclient import TestClient
    client = TestClient(orch.app)

    origin = work / 'origin'
    shutil.copytree(HERE / 'pr_cases' / 'base', origin)
    git('init', '-q', '-b', 'main', cwd=origin)
    git('add', '.', cwd=origin)
    base_sha = git('commit', '-qm', 'base', cwd=origin)
    ai = 'on' if os.environ.get('AOAI_ENDPOINT') else 'off (tools only)'
    print(f'10-PR test set | AI agents: {ai}\n')
    print(f"{'case':<32}{'expected':<10}{'decision':<24}{'posted':<10}{'seconds':>8}  result")
    results = []
    for n, case in enumerate(CASES, 1):
        git('checkout', '-q', base_sha, cwd=origin)
        git('checkout', '-q', '-B', case['id'], cwd=origin)
        for rel, text in case['files'].items():
            p = origin / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        git('add', '.', cwd=origin)
        sha = git('commit', '-qm', case['id'], cwd=origin)
        mock_github.PRS[(REPO, n)] = {'repo': REPO, 'number': n, 'head_sha': sha, 'head_ref': case['id'],
                                      'clone_url': str(origin), 'files': list(case['files']), 'author': 'dev',
                                      'title': case['id']}
        t0 = time.monotonic()
        if n == 1:   # the first PR goes through the signed webhook exactly as GitHub sends it
            body = json.dumps({'action': 'opened', 'number': n, 'pull_request': {'number': n},
                               'repository': {'full_name': REPO}}).encode()
            sig = 'sha256=' + hmac.new(os.environ['WEBHOOK_SECRET'].encode(), body, hashlib.sha256).hexdigest()
            unsigned = client.post('/webhooks/github', content=body, headers={'X-GitHub-Event': 'pull_request'})
            resp = client.post('/webhooks/github', content=body, headers={
                'X-GitHub-Event': 'pull_request', 'X-Hub-Signature-256': sig, 'X-GitHub-Delivery': 'd-1',
                'Content-Type': 'application/json'})
            dup = client.post('/webhooks/github', content=body, headers={
                'X-GitHub-Event': 'pull_request', 'X-Hub-Signature-256': sig, 'X-GitHub-Delivery': 'd-1',
                'Content-Type': 'application/json'})
            webhook = {'unsigned': unsigned.status_code, 'signed': resp.json().get('status'),
                       'duplicate': dup.json().get('status')}
            status = mock_github.STATUSES.get(sha, [{}])[-1]
            decision = 'block' if status.get('state') == 'failure' else 'approve' if status.get('state') == 'success' else 'none'
            summary = {'decision': decision, 'decision_reason': status.get('description')}
        else:
            summary = orch.scan_pull_request(REPO, n)
            decision = summary['decision']
        seconds = time.monotonic() - t0
        status = mock_github.STATUSES.get(sha, [{}])[-1]
        got = 'block' if decision == 'block' else 'approve'
        ok = got == case['expect'] and status.get('state') == ('failure' if got == 'block' else 'success')
        results.append({'case': case['id'], 'expected': case['expect'], 'decision': decision,
                        'github_status': status.get('state'), 'seconds': round(seconds, 1), 'correct': ok})
        print(f"{case['id']:<32}{case['expect']:<10}{decision:<24}{str(status.get('state')):<10}{seconds:>8.1f}  "
              f"{'PASS' if ok else 'FAIL'}")
        if not ok:
            print(f"    reason: {summary.get('decision_reason')} {summary.get('errors') or ''}")
    reviews = [e for e in mock_github.LOG if e['type'] in ('review', 'comment')]
    accuracy = sum(r['correct'] for r in results) / len(results)
    print(f"\nPR decision accuracy: {accuracy:.0%} (target 100%) | max latency {max(r['seconds'] for r in results)} s"
          f" | reviews posted: {len(reviews)}")
    print(f"Webhook checks: unsigned -> {webhook['unsigned']}, signed -> {webhook['signed']}, "
          f"same delivery again -> {webhook['duplicate']}")
    (HERE / 'pr_results.json').write_text(json.dumps({'ai': ai, 'accuracy': accuracy, 'webhook': webhook,
                                                       'results': results}, indent=2))
    server.should_exit = True
    return accuracy


if __name__ == '__main__':
    sys.exit(0 if main() == 1.0 else 1)
