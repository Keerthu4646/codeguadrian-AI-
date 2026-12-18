"""A small stand-in for the GitHub REST API (tests and offline PR-gate runs).

Start:  python evaluation\\mock_github.py   (port MOCK_GITHUB_PORT, default 8200)
Register a PR:  POST /_mock/pr {"repo": "o/r", "number": 1, "head_sha": "...", "head_ref": "...",
                                "clone_url": "<local path>", "files": [...], "diff": "...", "author": "dev"}
Inspect what the gate posted:  GET /_mock/log
"""
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

app = FastAPI(title='mock GitHub')
PRS: dict[tuple[str, int], dict] = {}
LOG: list[dict] = []
STATUSES: dict[str, list[dict]] = {}
CHECKS: dict[int, dict] = {}
REVIEWER = os.environ.get('MOCK_GITHUB_REVIEWER', 'codeguardian-bot')


def _pr(owner, name, number):
    pr = PRS.get((f'{owner}/{name}', int(number)))
    if not pr:
        raise HTTPException(404, 'Not Found')
    return pr


@app.post('/_mock/pr')
async def register(req: Request):
    d = await req.json()
    PRS[(d['repo'], int(d['number']))] = d
    return {'ok': True}


@app.get('/_mock/log')
def log():
    return LOG


@app.post('/_mock/reset')
def reset():
    PRS.clear(); LOG.clear(); STATUSES.clear(); CHECKS.clear()
    return {'ok': True}


@app.get('/repos/{owner}/{name}/pulls/{number}')
def get_pull(owner: str, name: str, number: int, req: Request):
    pr = _pr(owner, name, number)
    if 'diff' in req.headers.get('accept', ''):
        return PlainTextResponse(pr.get('diff', ''))
    return {'number': number, 'title': pr.get('title', f'PR {number}'), 'html_url': f'https://github.example/{owner}/{name}/pull/{number}',
            'user': {'login': pr.get('author', 'dev')},
            'head': {'sha': pr['head_sha'], 'ref': pr.get('head_ref', 'feature'), 'repo': {'clone_url': pr['clone_url']}},
            'base': {'ref': pr.get('base_ref', 'main')}}


@app.get('/repos/{owner}/{name}/pulls/{number}/files')
def pull_files(owner: str, name: str, number: int, page: int = 1):
    pr = _pr(owner, name, number)
    if page > 1:
        return []
    return [{'filename': f, 'status': 'modified', 'additions': 1, 'deletions': 0} for f in pr.get('files', [])]


@app.post('/repos/{owner}/{name}/statuses/{sha}')
async def status(owner: str, name: str, sha: str, req: Request):
    body = await req.json()
    STATUSES.setdefault(sha, []).append(body)
    LOG.append({'type': 'status', 'repo': f'{owner}/{name}', 'sha': sha, **body})
    return {'id': len(LOG), **body}


@app.get('/repos/{owner}/{name}/commits/{sha}/status')
def combined(owner: str, name: str, sha: str):
    latest = {}
    for s in STATUSES.get(sha, []):
        latest[s['context']] = s
    return {'statuses': list(latest.values())}


@app.post('/repos/{owner}/{name}/check-runs')
async def check_create(owner: str, name: str, req: Request):
    body = await req.json()
    cid = len(CHECKS) + 1
    CHECKS[cid] = body
    LOG.append({'type': 'check_run_created', 'id': cid, **body})
    return {'id': cid, **body}


@app.patch('/repos/{owner}/{name}/check-runs/{cid}')
async def check_update(owner: str, name: str, cid: int, req: Request):
    body = await req.json()
    CHECKS[cid].update(body)
    LOG.append({'type': 'check_run_completed', 'id': cid, **body})
    return {'id': cid, **CHECKS[cid]}


@app.post('/repos/{owner}/{name}/pulls/{number}/reviews')
async def review(owner: str, name: str, number: int, req: Request):
    body = await req.json()
    pr = _pr(owner, name, number)
    if pr.get('author') == REVIEWER and body.get('event') in ('APPROVE', 'REQUEST_CHANGES'):
        raise HTTPException(422, 'Can not approve your own pull request')
    LOG.append({'type': 'review', 'repo': f'{owner}/{name}', 'number': number, **body})
    return {'id': len(LOG), 'state': body.get('event')}


@app.post('/repos/{owner}/{name}/issues/{number}/comments')
async def comment(owner: str, name: str, number: int, req: Request):
    body = await req.json()
    LOG.append({'type': 'comment', 'repo': f'{owner}/{name}', 'number': number, **body})
    return {'id': len(LOG)}


# ---- write endpoints backed by a local git repository (MOCK_GITHUB_BACKING), used by github_pr_demo tests
import base64
import subprocess


def _git(*args):
    root = os.environ['MOCK_GITHUB_BACKING']
    env = {**os.environ, 'GIT_AUTHOR_NAME': 'dev', 'GIT_AUTHOR_EMAIL': 'd@e', 'GIT_COMMITTER_NAME': 'dev',
           'GIT_COMMITTER_EMAIL': 'd@e'}
    return subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, env=env, check=True).stdout.strip()


@app.get('/repos/{owner}/{name}')
def repo_info(owner: str, name: str):
    return {'default_branch': 'main', 'full_name': f'{owner}/{name}'}


@app.get('/repos/{owner}/{name}/git/ref/heads/{branch}')
def get_ref(owner: str, name: str, branch: str):
    return {'object': {'sha': _git('rev-parse', branch)}}


@app.post('/repos/{owner}/{name}/git/refs')
async def create_ref(owner: str, name: str, req: Request):
    body = await req.json()
    _git('branch', '-f', body['ref'].split('/')[-1], body['sha'])
    return {'ref': body['ref']}


@app.get('/repos/{owner}/{name}/contents/{path:path}')
def get_content(owner: str, name: str, path: str, ref: str = 'main'):
    raise HTTPException(404, 'Not Found')


@app.put('/repos/{owner}/{name}/contents/{path:path}')
async def put_content(owner: str, name: str, path: str, req: Request):
    body = await req.json()
    root = os.environ['MOCK_GITHUB_BACKING']
    _git('checkout', '-q', body['branch'])
    target = os.path.join(root, path)
    os.makedirs(os.path.dirname(target) or root, exist_ok=True)
    with open(target, 'wb') as fh:
        fh.write(base64.b64decode(body['content']))
    _git('add', path)
    _git('commit', '-qm', body['message'])
    _git('checkout', '-q', 'main')
    return {'content': {'path': path}}


@app.post('/repos/{owner}/{name}/pulls')
async def create_pull(owner: str, name: str, req: Request):
    body = await req.json()
    repo = f'{owner}/{name}'
    number = 1 + max([n for (r, n) in PRS if r == repo] or [0])
    files = _git('diff', '--name-only', f"{body['base']}...{body['head']}").splitlines()
    PRS[(repo, number)] = {'repo': repo, 'number': number, 'head_sha': _git('rev-parse', body['head']),
                           'head_ref': body['head'], 'clone_url': os.environ['MOCK_GITHUB_BACKING'],
                           'files': files, 'author': 'dev', 'title': body['title']}
    return {'number': number, 'html_url': f'https://github.example/{repo}/pull/{number}'}


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=int(os.environ.get('MOCK_GITHUB_PORT', 8200)), log_level='warning')
