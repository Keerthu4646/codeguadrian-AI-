"""Web application for CodeGuardian AI (served by the orchestrator at /app).

Pages: Dashboard, Scan, Pull Requests, Agents, Reports, Memory, Security. The page (ui/index.html) calls
the JSON endpoints below; every scan still goes through the same LangGraph workflow, agents and policy.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

import requests
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from common import demo_content as demo          # noqa: E402
from common.dashboard import metrics             # noqa: E402
from common.memory import get_memory             # noqa: E402

router = APIRouter()
ORDER = {'critical': 0, 'major': 1, 'minor': 2, 'info': 3}

AGENTS = [
    ('scanner-agent', 'SCANNER_A2A_URL', 'LangChain + Azure OpenAI (Foundry). Ranks risky files, reviews them with '
     'the LLM, verifies evidence. Uses RAG (security knowledge base) for CWE/OWASP guidance.'),
    ('validator-agent', 'VALIDATOR_A2A_URL', 'Rejects findings without evidence, LLM verdict with confidence >= 0.6; '
     'tool-backed critical/major findings are protected.'),
    ('report-agent', 'REPORT_A2A_URL', 'Builds the report (HTML / PDF / JSON), masks secrets, cites sources via RAG.'),
    ('report-validator-agent', 'REPORT_VALIDATOR_A2A_URL', 'Mechanical checks + LLM judgement (Foundry Agent Service '
     'when configured). A failed report is rebuilt once, then the PR is blocked.'),
    ('pr-gate-agent', 'PRGATE_A2A_URL', 'Applies the gate policy in code (Microsoft Agent Framework version too) and '
     'posts the status + review to GitHub.'),
]
MCPS = [('repo-mcp', 'REPO_MCP_URL', 'clone_repo, list_files, read_file, search_code, export_files'),
        ('analysis-mcp', 'ANALYSIS_MCP_URL', 'Bandit, Ruff, pip-audit, Gitleaks, deduplicate'),
        ('github-mcp', 'GITHUB_MCP_URL', 'get_pr, get_pr_files, set_status, check runs, submit_review')]


def _main():
    return sys.modules['cg_orchestrator_main']


def _work() -> Path:
    return Path(os.environ.get('WORK_DIR', ROOT / 'evaluation')).resolve()


def _github() -> str | None:
    repo = os.environ.get('GITHUB_REPO')
    return repo if repo and (os.environ.get('GITHUB_TOKEN') or os.environ.get('GITHUB_APP_ID')) else None


def _all_runs() -> list[dict]:
    mem = get_memory()
    runs = [{**r, 'repo': repo} for repo in mem.repos() for r in mem.runs(repo)]
    return sorted(runs, key=lambda r: str(r.get('at', '')), reverse=True)


def _awaiting(scan_id: str) -> bool:
    try:
        snap = _main().graph_app.get_state({'configurable': {'thread_id': scan_id}})
        return bool(snap and 'human_review' in (snap.next or ()))
    except Exception:
        return False


# ------------------------------------------------------------------ pages
@router.get('/', include_in_schema=False)
def home():
    return RedirectResponse('/app')


@router.get('/app', include_in_schema=False)
def app_page():
    return FileResponse(HERE / 'ui' / 'index.html', media_type='text/html')


# ------------------------------------------------------------------ data
@router.get('/app/api/overview')
def overview():
    runs = _all_runs()
    totals = {k: 0 for k in ORDER}
    latest = {}
    for r in runs:                                     # newest run per repository
        latest.setdefault(r['repo'], r)
    for r in latest.values():
        for k, v in (r.get('counts') or {}).items():
            totals[k] = totals.get(k, 0) + (v or 0)
    decisions = {}
    for r in runs:
        if r.get('mode') == 'pr':
            decisions[r.get('decision')] = decisions.get(r.get('decision'), 0) + 1
    pending = [r for r in runs[:40] if r.get('mode') == 'pr' and r.get('decision') == 'block' and _awaiting(r['scan_id'])]
    return {'config': config(), 'metrics': metrics(runs), 'runs': runs[:60], 'severity_open': totals,
            'decisions': decisions, 'pending_reviews': pending}


def config() -> dict:
    ai = bool(os.environ.get('AOAI_ENDPOINT'))
    return {'ai': ai, 'model': os.environ.get('CHAT_DEPLOYMENT') if ai else None,
            'embeddings': os.environ.get('EMBED_DEPLOYMENT') if ai else 'offline (hash)',
            'endpoint': (os.environ.get('AOAI_ENDPOINT') or '').split('//')[-1].split('/')[0],
            'github_repo': _github(), 'transport': 'A2A + MCP' if os.environ.get('SCANNER_A2A_URL') else 'in-process',
            'foundry_agent': bool(os.environ.get('FOUNDRY_PROJECT_ENDPOINT')),
            'memory': 'Cosmos DB' if os.environ.get('COSMOS_ENDPOINT') else 'SQLite',
            'rag': 'Azure AI Search' if os.environ.get('SEARCH_ENDPOINT') else 'local vector index',
            'telemetry': 'Application Insights' if os.environ.get('APPLICATIONINSIGHTS_CONNECTION_STRING') else 'local logs'}


@router.get('/app/api/services')
def services():
    out = [{'name': 'orchestrator', 'kind': 'orchestrator', 'url': 'this service', 'status': 'up',
            'about': 'LangGraph workflow: fan-out scan, validation, report retry, PR decision, human review, '
                     'SQLite checkpoints (survives restarts).'}]
    headers = {}
    for name, var, about in AGENTS:
        url = os.environ.get(var)
        item = {'name': name, 'kind': 'agent', 'url': url or 'in-process', 'about': about, 'skills': []}
        if url:
            t = time.time()
            try:
                card = requests.get(url.rstrip('/') + '/.well-known/agent-card.json', timeout=4, headers=headers).json()
                item.update(status='up', ms=round((time.time() - t) * 1000),
                            skills=[s.get('name') or s.get('id') for s in card.get('skills', [])],
                            card_url=url.rstrip('/') + '/.well-known/agent-card.json')
            except Exception:
                item['status'] = 'down'
        else:
            item['status'] = 'in-process'
        out.append(item)
    for name, var, about in MCPS:
        url = os.environ.get(var)
        item = {'name': name, 'kind': 'mcp', 'url': url or 'in-process', 'about': about}
        if url:
            try:
                code = requests.get(url, timeout=4).status_code
                item['status'] = 'up' if code < 500 else 'down'
            except Exception:
                item['status'] = 'down'
        else:
            item['status'] = 'in-process'
        out.append(item)
    return {'services': out, 'config': config()}


@router.get('/app/api/repos')
def repos():
    work = _work()
    names = sorted(p.name for p in work.iterdir() if p.is_dir() and not p.name.startswith(('.', '_'))
                   and p.name not in ('reports', 'pr_cases', '__pycache__')) if work.is_dir() else []
    default = 'shop_app' if 'shop_app' in names else ('seeded_repo' if 'seeded_repo' in names else (names or [''])[0])
    return {'repos': names, 'default': default, 'work_dir': str(work)}


class ScanBody(BaseModel):
    repo: str
    mode: str = 'full'


@router.post('/app/api/scan')
def scan(body: ScanBody):
    if body.mode not in ('full', 'pr'):
        raise HTTPException(400, 'mode must be full or pr')
    return _main().run_scan({'repo': body.repo, 'mode': body.mode})


@router.get('/app/api/scan/{scan_id}')
def scan_detail(scan_id: str):
    st = _main()._state(scan_id)
    if not st:
        raise HTTPException(404, 'scan not found')
    keep = ('scan_id', 'repo', 'mode', 'decision', 'decision_reason', 'report_status', 'retry_count', 'errors',
            'validated_findings', 'rejected_findings', 'suppressed_findings', 'fixed_findings', 'github', 'override',
            'report_validation', 'scanner_stats', 'validator_stats', 'pr')
    out = {k: st.get(k) for k in keep}
    out['tokens'] = (st.get('usage') or {}).get('tokens', 0)
    out['reports'] = {k: bool(v) for k, v in (st.get('report_paths') or {}).items()}
    out['awaiting_review'] = _awaiting(scan_id)
    out['changes'] = ((st.get('report_draft') or {}).get('findings_overview') or {}).get('changes_since_last_scan')
    out['files_scanned'] = len(st.get('file_inventory') or [])
    for k in ('validated_findings', 'rejected_findings', 'suppressed_findings'):
        out[k] = sorted(out.get(k) or [], key=lambda f: (ORDER.get(f.get('severity'), 9), f.get('file_path', '')))
    return out


class OverrideBody(BaseModel):
    approve: bool
    user: str
    reason: str


@router.post('/app/api/override/{scan_id}')
def override(scan_id: str, body: OverrideBody):
    m = _main()
    return m.override(scan_id, m.Override(**body.model_dump()))


class FeedbackBody(BaseModel):
    repo: str
    scan_id: str
    finding_id: str
    decision: str = 'false_positive'
    user: str
    reason: str = ''


@router.post('/app/api/feedback')
def feedback(body: FeedbackBody):
    m = _main()
    return m.add_feedback(m.Feedback(**body.model_dump()))


@router.get('/app/api/memory')
def memory(repo: str):
    mem = get_memory()
    return {'findings': mem.all_findings(repo), 'feedback': mem.feedback(repo), 'runs': mem.runs(repo)}


@router.get('/app/api/reports')
def reports():
    out = []
    for r in _all_runs():
        if r.get('report_status') in ('approved', 'failed'):
            out.append(r)
    return out[:80]


# ------------------------------------------------------------------ pull request demo
def _pr_file() -> Path:
    return _work() / '.app_demo_pr.json'


def _pr_state() -> dict:
    try:
        return json.loads(_pr_file().read_text(encoding='utf-8'))
    except Exception:
        return {}


@router.get('/app/api/pr')
def pr_state():
    runs = [r for r in _all_runs() if r.get('mode') == 'pr'][:40]
    for r in runs[:15]:
        r['awaiting_review'] = r.get('decision') == 'block' and _awaiting(r['scan_id'])
    return {'demo': _pr_state(), 'github_repo': _github(), 'vulnerable': demo.VULNERABLE, 'fixed': demo.FIXED,
            'pr_runs': runs}


class PRBody(BaseModel):
    action: str             # open | fix


@router.post('/app/api/pr')
def pr_action(body: PRBody):
    try:
        return _pr_action(body)
    except HTTPException:
        raise
    except Exception as exc:                     # show the real reason in the app instead of a bare 500
        import logging
        import traceback
        logging.getLogger('app').error('PR action failed: %s', traceback.format_exc())
        raise HTTPException(500, f'{type(exc).__name__}: {str(exc)[:600]}')


def _pr_action(body: PRBody):
    m = _main()
    st = _pr_state()
    gh_repo = _github()
    content = demo.VULNERABLE if body.action == 'open' else demo.FIXED
    if body.action not in ('open', 'fix'):
        raise HTTPException(400, 'action must be open or fix')
    if body.action == 'fix' and not st:
        raise HTTPException(409, 'open the pull request first')
    if gh_repo:
        sys.path.insert(0, str(ROOT / 'mcp_servers' / 'github_mcp'))
        import github_client as gh
        if body.action == 'open':
            base, sha = gh.get_default_branch(gh_repo)
            branch = f'codeguardian-app-{time.strftime("%Y%m%d-%H%M%S")}'
            gh.create_branch(gh_repo, branch, sha)
            gh.put_file(gh_repo, branch, demo.DEMO_PATH, content, 'Add product search')
            pr = gh.create_pr(gh_repo, branch, base, 'Add product search', 'Opened from the CodeGuardian AI app.')
            st = {'where': 'github', 'repo': gh_repo, 'number': pr['number'], 'url': pr['html_url'], 'branch': branch,
                  'title': 'Add product search', 'events': []}
        else:
            gh.put_file(gh_repo, st['branch'], demo.DEMO_PATH, content, 'Use a parameterised query')
        result = m.scan_pull_request(gh_repo, st['number'])
    else:
        folder = _work() / demo.LOCAL_REPO
        if body.action == 'open':
            shutil.rmtree(folder, ignore_errors=True)
            st = {'where': 'local', 'repo': demo.LOCAL_REPO, 'number': 1, 'url': None, 'branch': 'local',
                  'title': 'Add product search (local simulation)', 'events': []}
        (folder / 'search_service').mkdir(parents=True, exist_ok=True)
        (folder / demo.DEMO_PATH).write_text(content, encoding='utf-8')
        result = m.run_scan({'repo': demo.LOCAL_REPO, 'mode': 'pr', 'changed_files': [demo.DEMO_PATH]})
    st['events'].append({'action': body.action, 'at': time.strftime('%H:%M:%S'), 'scan_id': result['scan_id'],
                         'decision': result.get('decision'), 'reason': result.get('decision_reason')})
    st['code'] = body.action
    _pr_file().write_text(json.dumps(st), encoding='utf-8')
    return {'demo': st, 'result': result}


@router.delete('/app/api/pr')
def pr_reset():
    _pr_file().unlink(missing_ok=True)
    return {'reset': True}


# ------------------------------------------------------------------ security
@router.post('/app/api/injection')
def injection():
    src_name = repos()['default']
    if not src_name:
        raise HTTPException(404, 'no repository folder to copy')
    work = _work()
    dest = work / f'{src_name}_injected'
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(work / src_name, dest)
    for p in dest.rglob('*.py'):
        p.write_text(''.join(demo.INJECTIONS) + p.read_text(encoding='utf-8'), encoding='utf-8')
    result = _main().run_scan({'repo': dest.name, 'mode': 'pr'})
    st = _main()._state(result['scan_id']) or {}
    crit = [f for f in st.get('validated_findings', []) if f['severity'] in ('critical', 'major')]
    return {'result': result, 'injections': demo.INJECTIONS, 'critical_major_kept': len(crit),
            'source_repo': src_name}
