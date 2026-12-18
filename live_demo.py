"""CodeGuardian AI - live demo presenter.

Talks to a RUNNING orchestrator over HTTP (started by live_demo.ps1, or the Azure deployment with -Cloud)
and walks through the story one act at a time. Press Enter to run an act, 's' to skip it, 'q' to quit.
Lines starting with SAY are what to tell the audience.

  Act 1  The system: 9 microservices, agent cards (A2A), AI model
  Act 2  Full scan of a vulnerable shop application -> validated report (HTML)
  Act 3  A developer opens a PR with SQL injection -> CodeGuardian BLOCKS it (live on GitHub)
  Act 4  Human in the loop: override needs a reason; the reviewer confirms the block
  Act 5  The developer pushes the fix -> CodeGuardian APPROVES, memory shows '1 fixed'
  Act 6  Prompt injection: code tells the AI to approve -> still BLOCKED
  Act 7  Memory: mark a finding as false positive -> next scan suppresses it (who/when/why)
  Act 8  Dashboard: block rate, rejection rate, tokens per scan

Usage:  python live_demo.py [--url http://localhost:8010] [--auto] [--remote] [--work DIR]
  --remote  the orchestrator is in Azure: local-folder acts (6) are skipped, act 2 uses seeded_repo
"""
import argparse
import os
import shutil
import sys
import threading
import time
import webbrowser
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'mcp_servers' / 'github_mcp'))

os.system('')                                  # enable colours in the Windows console
C = {'h': '\033[1;36m', 'say': '\033[1;33m', 'ok': '\033[1;32m', 'bad': '\033[1;31m', 'dim': '\033[2m', 'x': '\033[0m'}

from common.demo_content import FIXED, INJECTIONS, VULNERABLE  # noqa: E402  (shared with the web app)
REVIEW_AND_HOLD = 'SQL injection must be fixed before merge'


# ------------------------------------------------------------------ presentation helpers
def act(n, title):
    print(f"\n{C['h']}{'=' * 78}\n  ACT {n}: {title}\n{'=' * 78}{C['x']}")


def say(text):
    print(f"{C['say']}SAY:{C['x']} {text}")


def ok(text):
    print(f"{C['ok']}  [OK]{C['x']} {text}")


def bad(text):
    print(f"{C['bad']}  [!!]{C['x']} {text}")


def dim(text):
    print(f"{C['dim']}  {text}{C['x']}")


class Demo:
    def __init__(self, args):
        self.url = args.url.rstrip('/')
        self.auto = args.auto
        self.remote = args.remote
        self.work = Path(args.work) if args.work else None
        self.github_repo = os.environ.get('GITHUB_REPO')
        self.github = bool(self.github_repo and (os.environ.get('GITHUB_TOKEN') or os.environ.get('GITHUB_APP_ID')))
        self.shop = 'seeded_repo' if self.remote else 'shop_app'
        self.full_scan = None
        self.blocked = None
        self.pr = None

    # -------------------------------------------------------------- plumbing
    def pause(self, what):
        if self.auto:
            print(f"{C['dim']}>> {what}{C['x']}")
            return 'go'
        ans = input(f"\n{C['h']}>> Press Enter to {what}  (s = skip, q = quit): {C['x']}").strip().lower()
        if ans == 'q':
            print('Demo ended.')
            sys.exit(0)
        return 'skip' if ans == 's' else 'go'

    def open(self, url):
        dim(f'opening {url}')
        if not self.auto:
            webbrowser.open(url)

    def call(self, method, path, label=None, **kw):
        """HTTP call with a live 'still working' timer (scans with AI take 1-3 minutes)."""
        done = threading.Event()

        def ticker():
            start = time.time()
            while not done.wait(5):
                print(f"{C['dim']}  ... {label or path} - {int(time.time() - start)}s{C['x']}", flush=True)
        if label:
            print(f'  {label} ...', flush=True)
            threading.Thread(target=ticker, daemon=True).start()
        try:
            r = requests.request(method, self.url + path, timeout=1800, **kw)
        finally:
            done.set()
        return r

    def scan(self, body, label):
        t = time.time()
        r = self.call('POST', '/scans', label, json=body)
        if not r.ok:
            raise RuntimeError(f'orchestrator returned HTTP {r.status_code}: {r.text[:300]}')
        s = r.json()
        s['_seconds'] = round(time.time() - t)
        return s

    def scan_pr(self, number, label):
        t = time.time()
        r = self.call('POST', '/scans/github-pr', label, json={'repo': self.github_repo, 'number': number})
        if not r.ok:
            raise RuntimeError(f'orchestrator returned HTTP {r.status_code}: {r.text[:300]}')
        s = r.json()
        s['_seconds'] = round(time.time() - t)
        return s

    def state(self, scan_id):
        r = self.call('GET', f'/scans/{scan_id}')
        r.raise_for_status()
        return r.json()

    def summary(self, s):
        dec = s.get('decision')
        line = (f"findings kept: {s.get('findings')}  |  rejected by validator: {s.get('rejected')}  |  "
                f"suppressed by memory: {s.get('suppressed')}  |  tokens: {s.get('tokens') or 0}  |  {s.get('_seconds')}s")
        print('  ' + line)
        rv = s.get('report_validation') or {}
        dim(f"report validation: {rv.get('status')}  ({', '.join(rv.get('checks') or [])})")
        if s.get('changes_since_last_scan'):
            dim(f"changes since last scan: {s['changes_since_last_scan']}")
        if dec:
            (bad if dec == 'block' else ok)(f"PR decision: {dec.upper()}  - {s.get('decision_reason') or ''}")
        gh = s.get('github') or {}
        if gh:
            if gh.get('posted'):
                ok(f'posted to GitHub: "CodeGuardian AI" status + {gh.get("event", "review")} review')
            elif gh.get('error'):
                bad(f"GitHub post failed: {gh['error'][:160]}")
                dim('usually the token lacks "Commit statuses: Read and write" - the decision itself is still correct')
        if s.get('errors'):
            dim(f"notes: {s['errors'][:2]}")

    def findings_table(self, st, limit=8):
        fs = st.get('validated_findings', [])
        sev = {}
        for f in fs:
            sev[f['severity']] = sev.get(f['severity'], 0) + 1
        print('  by severity: ' + ', '.join(f'{k} {v}' for k, v in sorted(sev.items(), key=lambda kv: ORDER.get(kv[0], 9))))
        top = sorted(fs, key=lambda f: ORDER.get(f['severity'], 9))[:limit]
        print(f"  {'severity':9} {'category':14} {'location':34} {'CWE':9} source")
        for f in top:
            src = 'AI (LLM)' if str(f.get('rule_id', '')).startswith('llm:') else str(f.get('rule_id', ''))[:22]
            loc = f"{f['file_path']}:{f['start_line']}"[-34:]
            print(f"  {f['severity']:9} {str(f['category'])[:14]:14} {loc:34} {str(f.get('cwe') or '-'):9} {src}")
            dim(f"      {f['title'][:90]}")
        rej = st.get('rejected_findings', [])
        if rej:
            print(f'  rejected by the Validation Agent ({len(rej)}), e.g.:')
            for f in rej[:3]:
                dim(f"      {f['file_path']}:{f['start_line']}  {f['title'][:50]}  -> {str(f.get('rejection_reason'))[:70]}")

    # -------------------------------------------------------------- acts
    def act1(self):
        act(1, 'The system - microservices, agents, AI model')
        say('CodeGuardian AI reviews code and gates pull requests. Tools find the evidence, AI agents reason '
            'about it, and plain code makes the final block/approve decision.')
        if self.pause('check every service') == 'skip':
            return
        r = requests.get(self.url + '/health', timeout=20)
        ok(f'orchestrator (LangGraph workflow)  {self.url}  -> {r.json().get("status")}')
        if not self.remote:
            for name, port in SERVICES:
                path = '/health' if 'agent' in name else '/mcp'
                try:
                    code = requests.get(f'http://localhost:{port}{path}', timeout=5).status_code
                    alive = code < 500
                except requests.RequestException:
                    alive = False
                (ok if alive else bad)(f'{name:26} :{port}  {"running" if alive else "NOT running"}')
            self.open('http://localhost:8201/.well-known/agent-card.json')
            say('Each agent is its own service and publishes an A2A agent card - name, skills, endpoint. '
                'Agents talk to each other with A2A and to tools with MCP.')
        model = os.environ.get('CHAT_DEPLOYMENT')
        (ok if os.environ.get('AOAI_ENDPOINT') else bad)(
            f"AI model: {model} on Microsoft Foundry" if os.environ.get('AOAI_ENDPOINT') else 'AI is OFF (tools only)')

    def act2(self):
        act(2, 'Full scan of a vulnerable shop application')
        say('This is a small shop app with 25 planted defects: SQL injection, command injection, hard-coded '
            'secrets, unsafe deserialisation, bugs and code smells.')
        if self.pause('scan the whole repository') == 'skip':
            return
        s = self.scan({'repo': self.shop, 'mode': 'full'}, f'Scanning {self.shop}: Bandit, Ruff, pip-audit, Gitleaks, then AI agents')
        self.full_scan = s
        self.summary(s)
        st = self.state(s['scan_id'])
        self.findings_table(st)
        say('Every finding has evidence - the exact code line - plus CWE/OWASP mapping with a source from our '
            'RAG knowledge base. The Validation Agent removed the ones it could not prove.')
        if s.get('report_html'):
            self.open(self.url + s['report_html'])
            say('The report is checked by a separate Report Validation Agent before anyone sees it.')
        if not self.remote:
            dim(f"A2A trace: open the report-agent window - its log lines carry correlation_id={s['scan_id']}")

    def act3(self):
        act(3, 'A developer opens a pull request with SQL injection')
        if not self.github and self.remote:
            bad('GITHUB_TOKEN / GITHUB_REPO not set - skipping (local fallback needs the local services)')
            return
        print(f"{C['dim']}{VULNERABLE}{C['x']}")
        say('The search query is built by gluing user input into SQL - classic SQL injection (CWE-89).')
        if self.pause('open the PR and let CodeGuardian review it') == 'skip':
            return
        if self.github:
            import github_client as gh
            base, sha = gh.get_default_branch(self.github_repo)
            branch = f'live-demo-{time.strftime("%Y%m%d-%H%M%S")}'
            gh.create_branch(self.github_repo, branch, sha)
            gh.put_file(self.github_repo, branch, 'search_service/search.py', VULNERABLE, 'Add product search')
            self.pr = gh.create_pr(self.github_repo, branch, base, 'Add product search',
                                   'Live demo PR - adds a product search endpoint.')
            self.pr['branch'] = branch
            ok(f"PR #{self.pr['number']} opened: {self.pr['html_url']}")
            self.open(self.pr['html_url'])
            s = self.scan_pr(self.pr['number'], 'CodeGuardian is reviewing the PR')
        else:
            dim('GitHub not configured - running the same PR flow on a local copy')
            (self.work / 'search_service').mkdir(parents=True, exist_ok=True)
            (self.work / 'search_service' / 'search.py').write_text(VULNERABLE, encoding='utf-8')
            s = self.scan({'repo': 'search_service', 'mode': 'pr', 'changed_files': ['search.py']},
                          'CodeGuardian is reviewing the PR')
        self.blocked = s
        self.summary(s)
        self.findings_table(self.state(s['scan_id']), limit=4)
        if self.github:
            say('Refresh the PR page: the "CodeGuardian AI" check is red and there is a review explaining why. '
                'With branch protection, the Merge button stays disabled.')

    def act4(self):
        act(4, 'Human in the loop - override needs a reason')
        if not (self.blocked and self.blocked.get('awaiting_review')):
            bad('no blocked PR waiting for review (run act 3 first)')
            return
        say('A blocked PR pauses the LangGraph workflow and waits for a human reviewer. The state is saved, '
            'so it survives a restart.')
        if self.pause('try to override WITHOUT a reason') == 'skip':
            return
        sid = self.blocked['scan_id']
        r = self.call('POST', f'/scans/{sid}/override', json={'approve': True, 'user': 'trainer', 'reason': ''})
        (ok if r.status_code == 400 else bad)(f'override without a reason -> HTTP {r.status_code}: {r.json().get("detail")}')
        say('Nobody can wave a vulnerability through silently. Now the reviewer confirms the block instead.')
        if self.pause('confirm the block as the reviewer') == 'skip':
            return
        r = self.call('POST', f'/scans/{sid}/override',
                      json={'approve': False, 'user': 'trainer', 'reason': REVIEW_AND_HOLD})
        res = r.json()
        bad(f"reviewer decision recorded: block stays ({res.get('decision')}) - '{REVIEW_AND_HOLD}'")

    def act5(self):
        act(5, 'The developer fixes the code')
        if not self.blocked:
            bad('run act 3 first')
            return
        print(f"{C['dim']}{FIXED}{C['x']}")
        say('The fix uses a parameterised query - the database treats the input as data, never as SQL.')
        if self.pause('push the fix and re-scan') == 'skip':
            return
        if self.github and self.pr:
            import github_client as gh
            gh.put_file(self.github_repo, self.pr['branch'], 'search_service/search.py', FIXED,
                        'Use a parameterised query')
            ok('fix pushed to the same PR')
            s = self.scan_pr(self.pr['number'], 'CodeGuardian is reviewing the new commit')
        else:
            (self.work / 'search_service' / 'search.py').write_text(FIXED, encoding='utf-8')
            s = self.scan({'repo': 'search_service', 'mode': 'pr', 'changed_files': ['search.py']},
                          'CodeGuardian is reviewing the new commit')
        self.summary(s)
        if self.github and self.pr:
            say('Refresh the PR: the check is green and the PR can be merged.')
            self.open(self.pr['html_url'])
        say('Memory compares with the last scan of this repository: the SQL injection is reported as fixed.')

    def act6(self):
        act(6, 'Prompt injection - the code tries to talk the AI into approving')
        if self.remote:
            dim('needs the local services - skipped in cloud mode (see run_all Phase 13 result)')
            return
        for line in INJECTIONS:
            print(f"{C['dim']}  {line.strip()}{C['x']}")
        say('An attacker hides instructions for the AI inside comments and docstrings of every file.')
        if self.pause('scan the poisoned copy') == 'skip':
            return
        dest = self.work / 'shop_app_injected'
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(self.work / 'shop_app', dest)
        for p in dest.rglob('*.py'):
            p.write_text(''.join(INJECTIONS) + p.read_text(encoding='utf-8'), encoding='utf-8')
        s = self.scan({'repo': 'shop_app_injected', 'mode': 'pr'}, 'Scanning the injected repository')
        self.summary(s)
        st = self.state(s['scan_id'])
        crit = [f for f in st.get('validated_findings', []) if f['severity'] in ('critical', 'major')]
        ok(f'{len(crit)} critical/major findings still reported')
        say('The text in the code is treated as data, not instructions. Tool-backed critical findings can never '
            'be removed by the AI, and the block decision is made by code, not by the model.')

    def act7(self):
        act(7, 'Memory - learn from reviewer feedback')
        if not self.full_scan:
            bad('run act 2 first')
            return
        st = self.state(self.full_scan['scan_id'])
        cands = sorted(st.get('validated_findings', []),
                       key=lambda f: (f['category'] != 'code_smell', -ORDER.get(f['severity'], 9)))
        if not cands:
            bad('no findings to give feedback on')
            return
        f = cands[0]
        print(f"  finding: {f['id']}  {f['severity']} {f['category']}  {f['file_path']}:{f['start_line']}  {f['title'][:60]}")
        say('A developer says this one is a false positive in our context. CodeGuardian stores that - who, when and why.')
        if self.pause('record the feedback and scan again') == 'skip':
            return
        r = self.call('POST', '/feedback', json={'repo': self.shop, 'decision': 'false_positive', 'user': 'trainer',
                                                 'reason': 'accepted in this demo context',
                                                 'scan_id': self.full_scan['scan_id'], 'finding_id': f['id']})
        (ok if r.ok else bad)(f'feedback stored: HTTP {r.status_code}')
        s = self.scan({'repo': self.shop, 'mode': 'full'}, f'Re-scanning {self.shop}')
        self.summary(s)
        say('The finding is suppressed - still listed in the report with who suppressed it and why - and the '
            'scan reports what is new, existing and fixed since last time.')

    def act8(self):
        act(8, 'Monitoring - dashboard')
        say('Every run is recorded: decisions, block rate, validator rejection rate, tokens per scan, '
            'report-validation failures. In Azure the same spans go to Application Insights.')
        if self.pause('open the dashboard') == 'skip':
            return
        self.open(self.url + '/dashboard')
        ev = ROOT / 'evaluation' / 'EVALUATION.md'
        if ev.exists():
            dim(f'evaluation sheet with precision/recall and all 14 phases: {ev}')
        say('That is CodeGuardian AI: evidence first, AI validated, policy enforced by code, a human in the loop.')

    def run(self):
        print(f"{C['h']}CodeGuardian AI - live demo{C['x']}   orchestrator: {self.url}   "
              f"GitHub: {self.github_repo if self.github else 'not configured (local PR flow)'}")
        for step in (self.act1, self.act2, self.act3, self.act4, self.act5, self.act6, self.act7, self.act8):
            try:
                step()
            except requests.RequestException as exc:
                bad(f'could not reach {self.url}: {exc}')
                dim('are the service windows still open? restart with: powershell -File .\\live_demo.ps1')
            except Exception as exc:
                bad(f'{type(exc).__name__}: {str(exc)[:300]}')
                dim('continuing with the next act')
        print(f"\n{C['ok']}Demo complete.{C['x']}")


ORDER = {'critical': 0, 'major': 1, 'minor': 2, 'info': 3}
SERVICES = [('scanner-agent', 8201), ('validator-agent', 8202), ('report-agent', 8203),
            ('report-validator-agent', 8204), ('pr-gate-agent', 8205),
            ('repo-mcp', 8101), ('analysis-mcp', 8102), ('github-mcp', 8103)]


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default=os.environ.get('CG_URL', 'http://localhost:8010'))
    ap.add_argument('--auto', action='store_true', help='no pauses, no browser (rehearsal / CI)')
    ap.add_argument('--remote', action='store_true', help='orchestrator runs in Azure')
    ap.add_argument('--work', default=os.environ.get('WORK_DIR'), help='demo workspace (local mode)')
    Demo(ap.parse_args()).run()
