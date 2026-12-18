"""GitHub REST client used by github-mcp (Phase 3 / Phase 10).

Auth (least privilege, section 9):
  - GitHub App (recommended): GITHUB_APP_ID + GITHUB_PRIVATE_KEY (PEM text or path) -> installation token;
    results are published as a Check Run named 'CodeGuardian AI' with line annotations.
  - Personal access token: GITHUB_TOKEN -> results are published as a commit status with context
    'CodeGuardian AI' (the Checks API is only available to GitHub Apps). Both can be required checks
    in branch protection.
GITHUB_API_URL can point to a test server.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import requests

CHECK_NAME = 'CodeGuardian AI'


def api_url() -> str:
    return os.environ.get('GITHUB_API_URL', 'https://api.github.com').rstrip('/')


def _app_jwt() -> str:
    import jwt
    key = os.environ['GITHUB_PRIVATE_KEY']
    if not key.strip().startswith('-----') and Path(key).is_file():
        key = Path(key).read_text()
    now = int(time.time())
    return jwt.encode({'iat': now - 60, 'exp': now + 540, 'iss': os.environ['GITHUB_APP_ID']}, key, algorithm='RS256')


_TOKENS: dict[str, tuple[str, float]] = {}


def uses_app() -> bool:
    return bool(os.environ.get('GITHUB_APP_ID') and os.environ.get('GITHUB_PRIVATE_KEY'))


def token_for(repo: str) -> str:
    if not uses_app():
        tok = os.environ.get('GITHUB_TOKEN')
        if not tok:
            raise RuntimeError('Set GITHUB_TOKEN (PAT) or GITHUB_APP_ID + GITHUB_PRIVATE_KEY')
        return tok
    cached = _TOKENS.get(repo)
    if cached and cached[1] > time.time() + 60:
        return cached[0]
    h = {'Authorization': f'Bearer {_app_jwt()}', 'Accept': 'application/vnd.github+json'}
    inst = requests.get(f'{api_url()}/repos/{repo}/installation', headers=h, timeout=30)
    inst.raise_for_status()
    r = requests.post(f"{api_url()}/app/installations/{inst.json()['id']}/access_tokens", headers=h, timeout=30)
    r.raise_for_status()
    _TOKENS[repo] = (r.json()['token'], time.time() + 3000)
    return _TOKENS[repo][0]


def _req(method: str, repo: str, path: str, accept: str = 'application/vnd.github+json', **kw):
    h = {'Authorization': f'Bearer {token_for(repo)}', 'Accept': accept, 'X-GitHub-Api-Version': '2022-11-28'}
    r = requests.request(method, f'{api_url()}{path}', headers=h, timeout=60, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f'GitHub {method} {path} -> {r.status_code}: {r.text[:300]}')
    return r


# ------------------------------------------------------------------ read
def get_pr(repo: str, number: int) -> dict:
    d = _req('GET', repo, f'/repos/{repo}/pulls/{number}').json()
    return {'number': number, 'title': d['title'], 'head_sha': d['head']['sha'], 'head_ref': d['head']['ref'],
            'base_ref': d['base']['ref'], 'clone_url': d['head']['repo']['clone_url'],
            'author': d['user']['login'], 'html_url': d['html_url']}


def get_pr_files(repo: str, number: int) -> list[dict]:
    files, page = [], 1
    while True:
        batch = _req('GET', repo, f'/repos/{repo}/pulls/{number}/files', params={'per_page': 100, 'page': page}).json()
        files += [{'filename': f['filename'], 'status': f['status'], 'additions': f['additions'],
                   'deletions': f['deletions']} for f in batch]
        if len(batch) < 100:
            return files
        page += 1


def get_pr_diff(repo: str, number: int) -> str:
    return _req('GET', repo, f'/repos/{repo}/pulls/{number}', accept='application/vnd.github.v3.diff').text


# ------------------------------------------------------------------ write (separate write scope)
def set_status(repo: str, sha: str, state: str, description: str, target_url: str = '') -> dict:
    """state: pending | success | failure | error"""
    body = {'state': state, 'context': CHECK_NAME, 'description': description[:140]}
    if target_url:
        body['target_url'] = target_url
    return _req('POST', repo, f'/repos/{repo}/statuses/{sha}', json=body).json()


def create_check_run(repo: str, sha: str) -> int:
    d = _req('POST', repo, f'/repos/{repo}/check-runs',
             json={'name': CHECK_NAME, 'head_sha': sha, 'status': 'in_progress'}).json()
    return d['id']


def update_check_run(repo: str, check_id: int, conclusion: str, title: str, summary: str,
                     annotations: list[dict] | None = None, details_url: str = '') -> dict:
    out = {'title': title, 'summary': summary[:65000], 'annotations': (annotations or [])[:50]}
    body = {'status': 'completed', 'conclusion': conclusion, 'output': out}
    if details_url:
        body['details_url'] = details_url
    return _req('PATCH', repo, f'/repos/{repo}/check-runs/{check_id}', json=body).json()


def post_comment(repo: str, number: int, body: str) -> dict:
    return _req('POST', repo, f'/repos/{repo}/issues/{number}/comments', json={'body': body}).json()


def submit_review(repo: str, number: int, event: str, body: str) -> dict:
    """event: APPROVE | REQUEST_CHANGES | COMMENT. GitHub does not allow approving or requesting changes on
    your own PR; in that case the review is posted as a comment instead."""
    try:
        return _req('POST', repo, f'/repos/{repo}/pulls/{number}/reviews', json={'event': event, 'body': body}).json()
    except RuntimeError as exc:
        if '422' not in str(exc):
            raise
        return {'fallback': 'comment', **post_comment(repo, number, f'**CodeGuardian AI review ({event})**\n\n{body}')}


def start_check(repo: str, sha: str) -> dict:
    """Mark the gate as in progress. Returns a handle for publish_result."""
    if uses_app():
        return {'kind': 'check_run', 'id': create_check_run(repo, sha), 'sha': sha}
    set_status(repo, sha, 'pending', 'Scan in progress')
    return {'kind': 'status', 'sha': sha}


def publish_result(repo: str, handle: dict, passed: bool, title: str, summary: str,
                   annotations: list[dict] | None = None, details_url: str = '') -> dict:
    if handle['kind'] == 'check_run':
        return update_check_run(repo, handle['id'], 'success' if passed else 'failure', title, summary,
                                annotations, details_url)
    return set_status(repo, handle['sha'], 'success' if passed else 'failure', title, details_url)


# ------------------------------------------------------------------ helpers for the PR demo (Phase 10)
def get_default_branch(repo: str) -> tuple[str, str]:
    d = _req('GET', repo, f'/repos/{repo}').json()
    ref = d['default_branch']
    sha = _req('GET', repo, f'/repos/{repo}/git/ref/heads/{ref}').json()['object']['sha']
    return ref, sha


def create_branch(repo: str, branch: str, from_sha: str) -> None:
    try:
        _req('POST', repo, f'/repos/{repo}/git/refs', json={'ref': f'refs/heads/{branch}', 'sha': from_sha})
    except RuntimeError as exc:
        if '422' not in str(exc):
            raise
        _req('PATCH', repo, f'/repos/{repo}/git/refs/heads/{branch}', json={'sha': from_sha, 'force': True})


def put_file(repo: str, branch: str, path: str, content: str, message: str) -> None:
    import base64
    body = {'message': message, 'content': base64.b64encode(content.encode()).decode(), 'branch': branch}
    try:
        existing = _req('GET', repo, f'/repos/{repo}/contents/{path}', params={'ref': branch}).json()
        body['sha'] = existing['sha']
    except RuntimeError:
        pass
    _req('PUT', repo, f'/repos/{repo}/contents/{path}', json=body)


def create_pr(repo: str, head: str, base: str, title: str, body: str = '') -> dict:
    try:
        d = _req('POST', repo, f'/repos/{repo}/pulls', json={'title': title, 'head': head, 'base': base, 'body': body}).json()
    except RuntimeError as exc:
        if '422' not in str(exc):
            raise
        owner = repo.split('/')[0]
        d = _req('GET', repo, f'/repos/{repo}/pulls', params={'head': f'{owner}:{head}', 'state': 'open'}).json()[0]
    return {'number': d['number'], 'html_url': d['html_url']}


def get_status(repo: str, sha: str) -> dict:
    d = _req('GET', repo, f'/repos/{repo}/commits/{sha}/status').json()
    mine = next((s for s in d.get('statuses', []) if s['context'] == CHECK_NAME), None)
    return mine or {}
