"""Phase 10 checkpoint on real GitHub: open two PRs in YOUR test repository and gate them.

  PR A adds a seeded SQL injection  -> expected BLOCK (failing 'CodeGuardian AI' status + request-changes review)
  PR B edits documentation only     -> expected APPROVE (passing status + approving review)

Needs in .env: GITHUB_TOKEN (fine-grained PAT on the test repo: Contents RW, Pull requests RW,
Commit statuses RW, Administration RW only if you use --protect) and GITHUB_REPO=owner/name.
Usage:  python evaluation\\github_pr_demo.py [--protect]
--protect also enables branch protection on the default branch requiring the 'CodeGuardian AI' check.
GitHub does not let you approve your own PR: then the review is posted as a PR comment instead.
"""
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'mcp_servers' / 'github_mcp'))
sys.path.insert(0, str(ROOT / 'services' / 'orchestrator'))

SQLI = ('import sqlite3\n\n\ndef search(term):\n    conn = sqlite3.connect("shop.db")\n'
        '    return conn.execute("SELECT * FROM products WHERE name LIKE \'%" + term + "%\'").fetchall()\n')


def main():
    repo = os.environ.get('GITHUB_REPO')
    if not (repo and (os.environ.get('GITHUB_TOKEN') or os.environ.get('GITHUB_APP_ID'))):
        print('SKIP: set GITHUB_TOKEN and GITHUB_REPO=owner/name in .env to run the real GitHub PR demo.')
        return None
    import github_client as gh
    os.environ.setdefault('HUMAN_REVIEW', 'off')
    from common.orchestrator import load
    orch = load()
    base, sha = gh.get_default_branch(repo)
    stamp = time.strftime('%Y%m%d%H%M%S')
    prs = []
    for kind, path, content, title, expect in [
            ('block', 'codeguardian_demo/search.py', SQLI, 'CodeGuardian demo: add product search', 'block'),
            ('docs', 'CODEGUARDIAN_DEMO.md', f'# CodeGuardian demo\n\nDocumentation-only change ({stamp}).\n',
             'CodeGuardian demo: docs update', 'approve')]:
        branch = f'codeguardian-demo-{kind}-{stamp}'
        gh.create_branch(repo, branch, sha)
        gh.put_file(repo, branch, path, content, title)
        pr = gh.create_pr(repo, branch, base, title, 'Opened by evaluation/github_pr_demo.py')
        prs.append((pr, expect))
        print(f"Opened {pr['html_url']}")
    if '--protect' in sys.argv:
        gh._req('PUT', repo, f'/repos/{repo}/branches/{base}/protection', json={
            'required_status_checks': {'strict': False, 'contexts': [gh.CHECK_NAME]},
            'enforce_admins': False, 'required_pull_request_reviews': None, 'restrictions': None})
        print(f"Branch protection on '{base}': '{gh.CHECK_NAME}' must pass before merging")
    ok = True
    for pr, expect in prs:
        result = orch.scan_pull_request(repo, pr['number'])
        got = 'block' if result['decision'] == 'block' else 'approve'
        ok &= got == expect
        print(f"PR #{pr['number']}: decision {result['decision']} (expected {expect}) -> "
              f"{'PASS' if got == expect else 'FAIL'} | GitHub: {result.get('github')}")
    print('Open the PR links above to see the CodeGuardian AI status and review.')
    return ok


if __name__ == '__main__':
    r = main()
    sys.exit(0 if r in (None, True) else 1)
