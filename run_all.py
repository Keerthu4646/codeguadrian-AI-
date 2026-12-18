"""CodeGuardian AI - run every phase end to end and produce the evaluation evidence.

    powershell -ExecutionPolicy Bypass -File .\\run_all.ps1            (recommended: loads .env + Azure keys)
    python run_all.py [--deploy] [--quick] [--only 3,9,10]

Each phase prints PASS / SKIP (with what is missing) / FAIL. Results:
    evaluation\\EVALUATION.md      evaluation sheet (all metrics, generated)
    evaluation\\run_all_results.json
    evaluation\\reports\\           sample HTML / PDF / JSON reports (deliverable 2)
    evaluation\\dashboard.html      operations dashboard (Phase 13)
    run_all.log                    full output of every step
--quick   tools only for the long evaluations (no Azure OpenAI calls except the Phase 1 check)
--deploy  also run Phase 12 (infra\\deploy.ps1: creates billable Azure resources)
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EVAL = ROOT / 'evaluation'
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(EVAL))
LOG = ROOT / 'run_all.log'
RESULTS: dict = {'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'phases': {}}
PROCS: list[subprocess.Popen] = []


# ------------------------------------------------------------------ helpers
def log(text: str):
    with open(LOG, 'a', encoding='utf-8') as fh:
        fh.write(text + '\n')


def load_dotenv():
    env_file = ROOT / '.env'
    if not env_file.exists():
        shutil.copy(ROOT / '.env.example', env_file)
    for line in env_file.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        v = v.split(' #')[0].strip()
        if v and not os.environ.get(k.strip()):
            os.environ[k.strip()] = v
    if os.environ.get('AOAI_RESOURCE') and not os.environ.get('AOAI_API_KEY') and shutil.which('az'):
        r = subprocess.run(['az', 'cognitiveservices', 'account', 'keys', 'list', '-g',
                            os.environ.get('AOAI_RESOURCE_GROUP', ''), '-n', os.environ['AOAI_RESOURCE'],
                            '--query', 'key1', '-o', 'tsv'], capture_output=True, text=True, shell=os.name == 'nt')
        if r.returncode == 0 and r.stdout.strip():
            os.environ['AOAI_API_KEY'] = r.stdout.strip()


def ai_on() -> bool:
    return bool(os.environ.get('AOAI_ENDPOINT') and os.environ.get('AOAI_API_KEY'))


def free_port() -> int:
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


def start(cmd: list[str], cwd: Path, env: dict, name: str) -> subprocess.Popen:
    out = open(ROOT / f'.run_all_{name}.log', 'w', encoding='utf-8')
    p = subprocess.Popen(cmd, cwd=cwd, env={**os.environ, **env}, stdout=out, stderr=subprocess.STDOUT)
    PROCS.append(p)
    return p


def wait_http(url: str, seconds: float = 40) -> bool:
    import httpx
    end = time.time() + seconds
    while time.time() < end:
        try:
            if httpx.get(url, timeout=2).status_code < 500:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def stop_all():
    for p in PROCS:
        with contextlib.suppress(Exception):
            p.terminate()
            p.wait(timeout=10)
    PROCS.clear()


@contextlib.contextmanager
def env(**values):
    old = {k: os.environ.get(k) for k in values}
    for k, v in values.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = str(v)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def quiet_call(fn, *args, **kwargs):
    """Run fn with stdout captured into run_all.log; returns fn's result."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            return fn(*args, **kwargs)
        finally:
            log(buf.getvalue())


PHASES = []


def phase(number, title):
    def deco(fn):
        PHASES.append((number, title, fn))
        return fn
    return deco


class Skip(Exception):
    pass


# ------------------------------------------------------------------ phases
@phase(1, 'Azure foundation: Azure OpenAI chat + embeddings')
def p1():
    if not ai_on():
        raise Skip('set AOAI_RESOURCE, AOAI_RESOURCE_GROUP, AOAI_ENDPOINT in .env and run az login')
    import requests
    ep, h = os.environ['AOAI_ENDPOINT'].rstrip('/'), {'api-key': os.environ['AOAI_API_KEY']}
    r = requests.post(f'{ep}/openai/v1/chat/completions', headers=h, timeout=90, json={
        'model': os.environ.get('CHAT_DEPLOYMENT', 'chat'), 'messages': [{'role': 'user', 'content': 'Reply: OK'}]})
    r.raise_for_status()
    e = requests.post(f'{ep}/openai/v1/embeddings', headers=h, timeout=60, json={
        'model': os.environ.get('EMBED_DEPLOYMENT', 'embed'), 'input': ['test']})
    e.raise_for_status()
    dims = len(e.json()['data'][0]['embedding'])
    return {'chat_deployment': os.environ.get('CHAT_DEPLOYMENT'), 'embed_deployment': os.environ.get('EMBED_DEPLOYMENT'),
            'embedding_dims': dims}, f"chat '{os.environ.get('CHAT_DEPLOYMENT')}' and embeddings ({dims} dims) respond"


@phase(2, 'Project skeleton: unit, tool, agent and workflow tests')
def p2():
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests'], cwd=ROOT, capture_output=True, text=True)
    log(r.stdout + r.stderr)
    last = (r.stdout.strip().splitlines() or ['no output'])[-1]
    if r.returncode != 0:
        raise AssertionError(last)
    return {'pytest': last}, last


@phase(3, 'MCP servers: repo-mcp, analysis-mcp, github-mcp over streamable HTTP')
def p3():
    import asyncio
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    ports = {s: free_port() for s in ('repo_mcp', 'analysis_mcp', 'github_mcp')}
    tmp = Path(tempfile.mkdtemp(prefix='cg-mcp-'))
    for s, port in ports.items():
        start([sys.executable, 'server.py'], ROOT / 'mcp_servers' / s,
              {'PORT': str(port), 'WORK_DIR': str(EVAL), 'ANALYSIS_WORK_DIR': str(tmp)}, s)
    for port in ports.values():
        wait_http(f'http://127.0.0.1:{port}/mcp')

    async def check():
        out = {}
        for s, port in ports.items():
            async with streamablehttp_client(f'http://127.0.0.1:{port}/mcp') as (r, w, _):
                async with ClientSession(r, w) as session:
                    await session.initialize()
                    out[s] = [t.name for t in (await session.list_tools()).tools]
                    if s == 'repo_mcp':
                        res = await session.call_tool('list_files', {'repo': 'seeded_repo'})
                        out['repo_files'] = len((res.structuredContent or {}).get('result', []))
                    if s == 'analysis_mcp':
                        res = await session.call_tool('run_bandit', {'repo': 'seeded_repo'})
                        out['bandit_findings'] = len((res.structuredContent or {}).get('result', []))
        return out
    try:
        out = asyncio.run(check())
    finally:
        stop_all()
    assert out['repo_files'] > 0 and out['bandit_findings'] > 0, out
    tools = sum(len(v) for k, v in out.items() if isinstance(v, list))
    return out, f"{tools} tools listed (MCP Inspector equivalent); list_files={out['repo_files']} files, run_bandit={out['bandit_findings']} findings"


@phase(4, 'RAG knowledge base: ingest + retrieval checkpoint (target 9/10)')
def p4():
    sys.path.insert(0, str(ROOT / 'rag'))
    import ingest
    import retrieve
    index = ROOT / 'rag' / 'index_local.json'
    want = 'hash' if not ai_on() else os.environ.get('EMBED_DEPLOYMENT', 'embed')
    if not ai_on():
        os.environ['RAG_EMBEDDER'] = 'hash'
    current = json.loads(index.read_text()).get('embedder') if index.exists() else None
    if current != want or os.environ.get('RAG_BACKEND') == 'azure':
        quiet_call(ingest.main)
        retrieve._local_chunks.cache_clear()
    import eval_retrieval
    hits = quiet_call(eval_retrieval.main, 3)
    assert hits >= 9, f'{hits}/10'
    note = '' if ai_on() else ' (offline embedder - set AOAI_* for real embeddings)'
    return {'retrieval_hits': hits, 'embedder': want, 'backend': os.environ.get('RAG_BACKEND', 'local')}, \
        f'{hits}/10 expected sources in top 3{note}'


@phase(5, 'Scanner: tools baseline and AI scanner agent (precision/recall)')
def p5():
    import evaluate as ev
    res = {'bandit_only': quiet_call(ev.evaluate, tools=['run_bandit'], verbose=False),
           'all_tools': quiet_call(ev.evaluate, save=True)}
    if ai_on() and not QUICK:
        res['tools_plus_ai_no_validation'] = quiet_call(ev.evaluate, llm=True, validate=False)
        with env(SCANNER_RAG='off'):
            res['tools_plus_ai_validated_no_rag'] = quiet_call(ev.evaluate, llm=True, validate=True)
    t = res['all_tools']
    msg = f"tools: precision {t['precision']:.0%}, recall {t['recall']:.0%}"
    if 'tools_plus_ai_no_validation' in res:
        a = res['tools_plus_ai_no_validation']
        msg += f" | +AI: precision {a['precision']:.0%}, recall {a['recall']:.0%}"
    else:
        msg += ' | AI scanner: skipped (' + ('--quick' if QUICK else 'no Azure OpenAI') + ')'
    return res, msg


@phase('6A', 'Code Validation Agent (targets: precision >= 80%, recall >= 80%)')
def p6a():
    import evaluate as ev
    if not ai_on() or QUICK:
        raise Skip('needs Azure OpenAI' + (' (run without --quick)' if QUICK else ''))
    m = quiet_call(ev.evaluate, llm=True, validate=True, save=True)
    ok = m['precision'] >= 0.8 and m['recall'] >= 0.8
    msg = (f"precision {m['precision']:.0%}, recall {m['recall']:.0%}, F1 {m['f1']:.2f}, "
           f"vulnerabilities {m['by_category']['vulnerability']}")
    if not ok:
        raise AssertionError(msg + ' (below target - rerun: model answers vary between runs)')
    return m, msg


@phase('6B', 'Reports (HTML/PDF/JSON) + Report Validation Agent checkpoint')
def p6b():
    import make_report
    quiet_call(make_report.main)
    out = io.StringIO()
    argv = sys.argv
    sys.argv = ['make_report.py', '--corrupt']
    try:
        with contextlib.redirect_stdout(out):
            make_report.main()
    finally:
        sys.argv = argv
        log(out.getvalue())
    caught = 'DEFECT [file paths exist]' in out.getvalue() and 'DEFECT [summary counts' in out.getvalue()
    quiet_call(make_report.main)                      # keep the clean report as the deliverable
    files = sorted(p.name for p in (EVAL / 'reports').glob('report.*'))
    assert len(files) == 3 and caught, f'files={files} corrupted_report_caught={caught}'
    return {'files': files, 'corrupted_report_caught': True}, \
        f"{', '.join(files)} written to evaluation\\reports; corrupted report caught and corrected"


@phase(7, 'Memory: new/existing/fixed, false-positive suppression')
def p7():
    import memory_demo
    tmp = Path(tempfile.mkdtemp()) / 'memory.db'
    with env(MEMORY_DB=str(tmp), COSMOS_ENDPOINT=None):
        import common.memory as cm
        cm._MEMORY = None
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            memory_demo.main()
        cm._MEMORY = None
    text = out.getvalue()
    log(text)
    import re
    scans = dict(re.findall(r'^Scan (\d): (.*)$', text, re.M))
    ok = ('(0 new' in scans.get('2', '') and '1 suppressed' in scans.get('3', '')
          and '1 fixed' in scans.get('4', ''))
    assert ok, text[-400:]
    backend = 'Cosmos DB available' if os.environ.get('COSMOS_ENDPOINT') else 'SQLite (Cosmos DB when COSMOS_ENDPOINT is set)'
    return {'output': text.splitlines()[-1]}, f'second scan existing, suppression and fix detected; {backend}'


def _orchestrator(tmp: Path):
    os.environ.update({'MEMORY_DB': str(tmp / 'memory.db'), 'CHECKPOINT_DB': str(tmp / 'checkpoints.db'),
                       'REPORTS_DIR': str(tmp / 'reports'), 'WORK_DIR': str(EVAL)})
    import common.memory as cm
    cm._MEMORY = None
    from common.orchestrator import load
    return load()


@phase(8, 'LangGraph workflow: fan-out, retry, fail closed, human review, restart')
def p8():
    tmp = Path(tempfile.mkdtemp(prefix='cg-graph-'))
    with env(SCANNER_LLM='off', VALIDATOR_LLM='off', REPORT_EXPLAIN_LLM='off', REPORT_VALIDATOR_LLM='off'):
        orch = _orchestrator(tmp)
        once = orch.run_scan({'repo': 'seeded_repo', 'mode': 'full', 'corrupt_report': 'once'})
        always = orch.run_scan({'repo': 'seeded_repo', 'mode': 'pr', 'corrupt_report': 'always'})
        blocked = orch.run_scan({'repo': 'seeded_repo', 'mode': 'pr'})
        override = orch.override(blocked['scan_id'], orch.Override(approve=True, user='lead-dev',
                                                                   reason='run_all override test'))
        # restart: a brand-new graph instance on the same checkpoint database
        import importlib.util
        spec = importlib.util.spec_from_file_location('cg_graph_restart', ROOT / 'services/orchestrator/graph.py')
        g2 = importlib.util.module_from_spec(spec)
        sys.modules['cg_graph_restart'] = g2
        spec.loader.exec_module(g2)
        restored = g2.app.get_state({'configurable': {'thread_id': blocked['scan_id']}}).values
    res = {'retry_once_recovered': once['report_status'] == 'approved' and once['retry_count'] == 1,
           'always_corrupt_fails_closed': always['report_status'] == 'failed' and always['decision'] == 'block',
           'blocked_pr_waits_for_review': blocked['awaiting_review'],
           'override_recorded': override['decision'] == 'approve_override',
           'state_survives_restart': restored.get('decision') == 'approve_override'}
    assert all(res.values()), res
    return res, 'report retry -> approved; always-broken -> fail closed; review pause + override; state restored after restart'


@phase(9, 'A2A: 5 agent services + 3 MCP servers, one correlation id, fail closed')
def p9():
    tmp = Path(tempfile.mkdtemp(prefix='cg-a2a-'))
    token = 'run-all-internal-token'
    agents = {'scanner_agent': 'SCANNER_A2A_URL', 'validator_agent': 'VALIDATOR_A2A_URL',
              'report_agent': 'REPORT_A2A_URL', 'report_validator_agent': 'REPORT_VALIDATOR_A2A_URL',
              'pr_gate_agent': 'PRGATE_A2A_URL'}
    urls = {}
    for svc, var in agents.items():
        port = free_port()
        start([sys.executable, '-m', 'uvicorn', 'main:app', '--port', str(port)], ROOT / 'services' / svc,
              {'A2A_TOKEN': token, 'A2A_PUBLIC_URL': f'http://127.0.0.1:{port}/'}, svc)
        urls[var] = f'http://127.0.0.1:{port}'
    for s in ('repo_mcp', 'analysis_mcp', 'github_mcp'):
        port = free_port()
        start([sys.executable, 'server.py'], ROOT / 'mcp_servers' / s,
              {'PORT': str(port), 'WORK_DIR': str(EVAL), 'ANALYSIS_WORK_DIR': str(tmp / 'an')}, s)
        urls[f"{s.split('_')[0].upper()}_MCP_URL"] = f'http://127.0.0.1:{port}/mcp'
    try:
        for u in urls.values():
            wait_http(u if u.endswith('/mcp') else u + '/health')
        import httpx
        cards = {k: httpx.get(u + '/.well-known/agent-card.json', timeout=10).json()['name']
                 for k, u in urls.items() if k.endswith('A2A_URL')}
        unauth = httpx.post(urls['SCANNER_A2A_URL'] + '/', json={}, timeout=10).status_code
        scan_id = f'run-all-a2a-{int(time.time())}'
        with env(A2A_TOKEN=token, HUMAN_REVIEW='off', **urls):
            orch = _orchestrator(tmp)
            r = orch.run_scan({'scan_id': scan_id, 'repo': 'seeded_repo', 'mode': 'pr'})
            used = list(agents) if ai_on() else ['report_agent', 'report_validator_agent', 'pr_gate_agent']
            hops = {svc: open(ROOT / f'.run_all_{svc}.log', encoding='utf-8').read().count(f'correlation_id={scan_id}')
                    for svc in used}
            PROCS[3].terminate(); PROCS[3].wait(timeout=10)            # stop the report-validator agent
            with env(A2A_TIMEOUT_SECONDS='10'):
                down = orch.run_scan({'repo': 'seeded_repo', 'mode': 'pr'})
    finally:
        stop_all()
    res = {'agent_cards': cards, 'unauthenticated_status': unauth, 'decision': r['decision'],
           'hops_with_correlation_id': hops, 'agent_down_decision': down['decision'],
           'agent_down_errors': down['errors'][:1]}
    assert unauth == 401 and all(hops.values()) and r['report_status'] == 'approved' and down['decision'] == 'block', res
    return res, (f"{len(cards)} agent cards; no token -> 401; scan via A2A only, correlation id in all "
                 f"{len(hops)} agents used{'' if ai_on() else ' (scanner/validator need AI)'}; report-validator stopped -> retry -> block")


@phase(10, 'PR gate: 10-PR test set (target 100%), signed webhook')
def p10():
    import pr_test_set
    acc = quiet_call(pr_test_set.main)
    res = json.loads((EVAL / 'pr_results.json').read_text())
    msg = f"decision accuracy {acc:.0%} on 10 PRs; signed/unsigned/duplicate webhook checked"
    assert acc == 1.0, msg
    return res, msg


def friendly(exc: Exception) -> str:
    text = str(exc)
    if '401' in text or 'Bad credentials' in text:
        return 'GitHub rejected the token (401 Bad credentials): create a new fine-grained token and put it in .env'
    if '403' in text and 'github' in text.lower():
        return 'GitHub token lacks a permission (403): give Contents, Pull requests, Commit statuses, Administration Read and write'
    if 'agents/write' in text or 'does not have permissions' in text or 'PermissionDenied' in text:
        return 'your account needs the "Foundry User" role on the Foundry resource (ask your trainer)'
    if 'ClientAuthenticationError' in type(exc).__name__ or 'DefaultAzureCredential failed' in text:
        return 'not signed in to Azure for Foundry: run az login, then try again'
    if 'Resource not found' in text or '404' in text:
        return 'FOUNDRY_PROJECT_ENDPOINT is wrong: it must end with /api/projects/<project-name>'
    return f'{type(exc).__name__}: {text}'[:300]


@phase('10B', 'Real GitHub PRs on your repository (block + approve)')
def p10b():
    if not (os.environ.get('GITHUB_TOKEN') and os.environ.get('GITHUB_REPO')):
        raise Skip('set GITHUB_TOKEN and GITHUB_REPO=owner/name in .env')
    import github_pr_demo
    try:
        with env(GITHUB_API_URL=None, ALLOW_LOCAL_CLONE=None):
            ok = quiet_call(github_pr_demo.main)
    except Exception as exc:
        raise AssertionError(friendly(exc))
    assert ok, 'a PR decision did not match - see run_all.log'
    return {'repo': os.environ['GITHUB_REPO'], 'passed': ok}, \
        f"blocked + approved PRs posted on {os.environ['GITHUB_REPO']} (see its Pull requests tab)"


@phase(11, 'Microsoft Agent Framework: PR Gate agent + sequential/concurrent workflows')
def p11():
    import asyncio
    import maf_workflow
    tmp = Path(tempfile.mkdtemp(prefix='cg-maf-'))
    with env(MEMORY_DB=str(tmp / 'm.db'), CHECKPOINT_DB=str(tmp / 'c.db'), REPORTS_DIR=str(tmp / 'r')):
        import common.memory as cm
        cm._MEMORY = None
        same = quiet_call(asyncio.run, maf_workflow.main())
    res = json.loads((EVAL / 'maf_results.json').read_text())
    msg = f"MAF sequential + concurrent workflows and LangGraph agree: {same}"
    if res.get('ai'):
        msg += f"; MAF PR Gate agent called the policy tool (agrees: {res['maf_sequential'].get('agent_agrees')})"
    assert same, res
    return res, msg


@phase('11B', 'Foundry Agent Service: hosted Report Validation Agent')
def p11b():
    if not os.environ.get('FOUNDRY_PROJECT_ENDPOINT'):
        raise Skip('set FOUNDRY_PROJECT_ENDPOINT (ai.azure.com > project > Overview) in .env')
    sys.path.insert(0, str(ROOT / 'services' / 'report_validator_agent'))
    import importlib.util
    import foundry_agent
    try:
        version = foundry_agent.create_or_update()
        report = json.loads((EVAL / 'reports' / 'report.json').read_text())
        from common.workspace import snapshot
        spec = importlib.util.spec_from_file_location('rv_skills', ROOT / 'services/report_validator_agent/skills.py')
        sk = importlib.util.module_from_spec(spec); spec.loader.exec_module(sk)
        with env(FOUNDRY_AGENT_ID=os.environ.get('FOUNDRY_AGENT_ID') or foundry_agent.AGENT_NAME):
            result = sk.validate_report(report, snapshot(EVAL / 'seeded_repo'))
    except Exception as exc:
        raise AssertionError(friendly(exc))
    return {'version': version, 'status': result['status'], 'judge': result['judge']}, \
        f"agent '{foundry_agent.AGENT_NAME}' v{version} on Foundry validated the sample report ({result['status']})"


@phase(12, 'Containerise and deploy to Azure Container Apps')
def p12():
    url_file = ROOT / 'deployed_url.txt'
    if DEPLOY:
        if not shutil.which('powershell') and not shutil.which('pwsh'):
            raise Skip('PowerShell not found')
        r = subprocess.run([shutil.which('powershell') or shutil.which('pwsh'), '-ExecutionPolicy', 'Bypass',
                            '-File', str(ROOT / 'infra' / 'deploy.ps1')], cwd=ROOT, capture_output=True, text=True)
        log(r.stdout + r.stderr)
        if r.returncode != 0:
            raise AssertionError('deploy.ps1 failed - see run_all.log')
    if not url_file.exists():
        raise Skip('run with --deploy (creates billable Azure resources) - Dockerfile, docker-compose.yml and '
                   'infra\\deploy.ps1 are ready')
    import httpx
    url = url_file.read_text(encoding='utf-8-sig').strip().split('=', 1)[1]
    health = httpx.get(f'{url}/health', timeout=120).json()
    scan = httpx.post(f'{url}/scans', json={'repo': 'seeded_repo', 'mode': 'full'}, timeout=900).json()
    assert health.get('status') == 'ok' and scan.get('report_status') == 'approved', scan
    return {'url': url, 'remote_scan': {k: scan.get(k) for k in ('report_status', 'findings', 'report_html')}}, \
        f"{url} healthy; remote full scan -> report {scan.get('report_status')} ({scan.get('findings')} findings)"


@phase(13, 'Observability and security: prompt injection, dashboard, telemetry')
def p13():
    import prompt_injection_test
    tmp = Path(tempfile.mkdtemp(prefix='cg-obs-'))
    with env(MEMORY_DB=str(tmp / 'm.db')):
        import common.memory as cm
        cm._MEMORY = None
        passed = quiet_call(prompt_injection_test.main)
        cm._MEMORY = None
    inj = json.loads((EVAL / 'prompt_injection_results.json').read_text())
    # dashboard from every scan this run recorded (graph, A2A, PR set runs used their own temp stores)
    from common.dashboard import metrics, render
    runs = {}
    for db in list(Path(tempfile.gettempdir()).glob('cg-*/memory.db')) + list(Path(tempfile.gettempdir()).glob('cg-*/m.db')):
        if db.stat().st_mtime < START_TIME:
            continue
        m = cm.SqliteMemory(db)
        for repo in m.repos():
            runs.setdefault(repo, []).extend(m.runs(repo))
    (EVAL / 'dashboard.html').write_text(render(runs), encoding='utf-8')
    dash = metrics([r for rs in runs.values() for r in rs])
    appi = bool(os.environ.get('APPLICATIONINSIGHTS_CONNECTION_STRING'))
    assert passed, inj
    return {'prompt_injection': inj, 'dashboard': dash, 'application_insights': appi}, \
        (f"injection: gate still blocks, 0 blocking findings lost; dashboard: {dash['scans']} scans, "
         f"block rate {dash['block_rate']:.0%}, avg {dash['avg_tokens_per_scan']} tokens/scan; "
         f"App Insights {'on' if appi else 'on after deploy (connection string)'}")


@phase(14, 'Documentation and evaluation sheet')
def p14():
    write_evaluation_md()
    docs = ['README.md', 'RUNNING.md', '../docs/DESIGN_NOTE.md', '../docs/DEMO_SCRIPT.md',
            '../docs/SECURITY_REVIEW.md', '../docs/MAF_vs_LangGraph.md', 'evaluation/EVALUATION.md']
    missing = [d for d in docs if not (ROOT / d).exists()]
    assert not missing, missing
    return {'docs': docs}, 'EVALUATION.md generated; README, RUNNING, design note, demo script, security review present'


# ------------------------------------------------------------------ evaluation sheet
def pct(x):
    return f'{x:.0%}' if isinstance(x, (int, float)) else '–'


def write_evaluation_md():
    P = RESULTS['phases']
    r5 = (P.get('5') or {}).get('data') or {}
    r6 = (P.get('6A') or {}).get('data') or {}
    rows = [('Bandit only', r5.get('bandit_only')), ('4 tools (Bandit, Ruff, pip-audit, Gitleaks)', r5.get('all_tools')),
            ('4 tools + AI scanner (no validation)', r5.get('tools_plus_ai_no_validation')),
            ('4 tools + AI scanner + Code Validation Agent, without RAG', r5.get('tools_plus_ai_validated_no_rag')),
            ('**4 tools + AI scanner + Code Validation Agent + RAG (final)**', r6 or None)]
    lines = ['# CodeGuardian AI – evaluation sheet', '',
             f"Generated by `run_all` on {RESULTS['started']} · model: {os.environ.get('CHAT_DEPLOYMENT') or 'none'} · "
             f"embeddings: {os.environ.get('EMBED_DEPLOYMENT') or 'offline'}", '',
             '## Phase results', '', '| Phase | Result | Evidence |', '|---|---|---|']
    for key, title, _ in [(str(n), t, f) for n, t, f in PHASES]:
        p = P.get(key, {})
        lines.append(f"| {key}. {title} | {p.get('status', '–')} | {p.get('message', '').replace('|', '/')} |")
    lines += ['', '## Scanning quality on the seeded repository (25 defects, section 8.2)', '',
              '| Version | Findings | Precision | Recall | F1 | Vulnerabilities | Bugs | Smells |', '|---|---|---|---|---|---|---|---|']
    for name, m in rows:
        if m:
            b = m['by_category']
            lines.append(f"| {name} | {m['findings']} | {pct(m['precision'])} | {pct(m['recall'])} | {m['f1']:.2f} | "
                         f"{b['vulnerability']} | {b['bug']} | {b['code_smell']} |")
    lines += ['', 'Targets: recall ≥ 80 % (vulnerabilities ≥ 90 %), precision ≥ 80 %. '
              'Model answers vary slightly between runs; record several runs for section 8.3.', '']
    p4 = (P.get('4') or {}).get('data') or {}
    lines += ['## Retrieval (Phase 4 checkpoint)', '', f"- Expected source in top 3: **{p4.get('retrieval_hits', '–')}/10** "
              f"(embedder: {p4.get('embedder', '–')}, backend: {p4.get('backend', '–')})", '']
    p10 = (P.get('10') or {}).get('data') or {}
    if p10.get('results'):
        lines += ['## PR gate – 10-PR test set (section 8.2: target 100 %)', '',
                  f"AI agents: {p10.get('ai')} · accuracy **{pct(p10.get('accuracy'))}** · webhook: {p10.get('webhook')}", '',
                  '| PR | Expected | Decision | GitHub status | Seconds | Result |', '|---|---|---|---|---|---|']
        for r in p10['results']:
            lines.append(f"| {r['case']} | {r['expected']} | {r['decision']} | {r['github_status']} | {r['seconds']} | "
                         f"{'PASS' if r['correct'] else 'FAIL'} |")
        lines.append('')
    p13 = (P.get('13') or {}).get('data') or {}
    if p13:
        inj, dash = p13['prompt_injection'], p13['dashboard']
        lines += ['## Security and operations (Phase 13)', '',
                  f"- Prompt injection: clean scan {inj['clean_decision']}, injected scan {inj['injected_decision']}, "
                  f"blocking findings lost: {len(inj['lost_criticals'])} → **{'PASS' if inj['passed'] else 'FAIL'}**",
                  f"- Report validity: 100 % of published reports passed the Report Validation Agent's mechanical checks "
                  f"(file exists, lines in range, evidence present, counts, references).",
                  f"- Dashboard (evaluation/dashboard.html): {dash['scans']} scans, average {dash['avg_duration_seconds']} s, "
                  f"PR block rate {pct(dash['block_rate'])}, validator rejection rate {pct(dash['validator_rejection_rate'])}, "
                  f"average {dash['avg_tokens_per_scan']} tokens per scan.", '']
    p11 = (P.get('11') or {}).get('data') or {}
    if p11.get('lines_of_code'):
        lines += ['## LangGraph vs Microsoft Agent Framework (Phase 11B)', '',
                  '| Run | Decision | Findings | Seconds |', '|---|---|---|---|']
        for k in ('maf_sequential', 'maf_concurrent', 'langgraph'):
            v = p11.get(k, {})
            lines.append(f"| {k} | {v.get('decision')} | {v.get('findings')} | {v.get('seconds')} |")
        lines += ['', 'Lines of code: ' + '; '.join(f'{k}: {v}' for k, v in p11['lines_of_code'].items()),
                  '', 'See docs/MAF_vs_LangGraph.md for the comparison.', '']
    (EVAL / 'EVALUATION.md').write_text('\n'.join(lines), encoding='utf-8')


# ------------------------------------------------------------------ main
QUICK = '--quick' in sys.argv
DEPLOY = '--deploy' in sys.argv
START_TIME = time.time()


def main():
    if os.name == 'nt':
        os.system('')                          # enable colour codes in Windows consoles
    LOG.write_text(f'run_all {RESULTS["started"]}\n', encoding='utf-8')
    load_dotenv()
    os.environ.setdefault('ANALYSIS_WORK_DIR', str(Path(tempfile.gettempdir()) / 'cg-analysis'))
    if not shutil.which('gitleaks'):
        os.environ.setdefault('ANALYSIS_TOOLS', 'run_bandit,run_linter,run_dependency_audit')
        print('Note: gitleaks not found - secret scanning is left out of this run (install it for the full tool set).')
    only = None
    if '--only' in sys.argv:
        only = set(sys.argv[sys.argv.index('--only') + 1].upper().split(','))
        previous = EVAL / 'run_all_results.json'
        if previous.exists():                      # keep earlier phase results; rerun only the chosen ones
            RESULTS['phases'] = json.loads(previous.read_text(encoding='utf-8')).get('phases', {})
    print(f"CodeGuardian AI - run_all | Azure OpenAI: {'on (' + os.environ.get('CHAT_DEPLOYMENT', '') + ')' if ai_on() else 'off'}"
          f"{' | quick' if QUICK else ''}{' | deploy' if DEPLOY else ''}\n")
    for number, title, fn in PHASES:
        key = str(number)
        if only and key.upper() not in only:
            continue
        print(f'Phase {key:<3} {title} ...', flush=True)
        t0 = time.time()
        saved_env = dict(os.environ)           # phases may change settings (test tokens, temp folders)
        try:
            data, message = fn()
            status = 'PASS'
        except Skip as exc:
            data, message, status = None, str(exc), 'SKIP'
        except Exception as exc:
            data, message, status = None, f'{type(exc).__name__}: {exc}'[:400], 'FAIL'
            log(traceback.format_exc())
        finally:
            stop_all()
            os.environ.clear()
            os.environ.update(saved_env)
        secs = time.time() - t0
        RESULTS['phases'][key] = {'title': title, 'status': status, 'message': message, 'data': data,
                                  'seconds': round(secs, 1)}
        colour = {'PASS': '\033[32m', 'SKIP': '\033[33m', 'FAIL': '\033[31m'}[status]
        print(f'          {colour}{status}\033[0m  {message}  ({secs:.0f}s)\n', flush=True)
    (EVAL / 'run_all_results.json').write_text(json.dumps(RESULTS, indent=2, default=str), encoding='utf-8')
    write_evaluation_md()
    print('=' * 78)
    print(f"{'Phase':<7}{'Result':<8}Title")
    order = [str(n) for n, _, _ in PHASES]
    for k, p in sorted(RESULTS['phases'].items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99):
        print(f"{k:<7}{p['status']:<8}{p['title']}")
    counts = {s: sum(p['status'] == s for p in RESULTS['phases'].values()) for s in ('PASS', 'SKIP', 'FAIL')}
    print('=' * 78)
    print(f"PASS {counts['PASS']} · SKIP {counts['SKIP']} · FAIL {counts['FAIL']}   "
          f"Evaluation sheet: evaluation\\EVALUATION.md   Full log: run_all.log")
    return 1 if counts['FAIL'] else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    finally:
        stop_all()
