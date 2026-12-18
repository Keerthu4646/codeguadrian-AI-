"""Phase 10: real-GitHub demo script against the GitHub stand-in (two PRs: block + approve)."""
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_github_pr_demo_blocks_sqli_and_approves_docs(tmp_path, monkeypatch):
    import uvicorn
    backing = tmp_path / 'backing'
    backing.mkdir()
    (backing / 'README.md').write_text('# demo\n')
    env = {**os.environ, 'GIT_AUTHOR_NAME': 'd', 'GIT_AUTHOR_EMAIL': 'd@e', 'GIT_COMMITTER_NAME': 'd',
           'GIT_COMMITTER_EMAIL': 'd@e'}
    for cmd in (['init', '-q', '-b', 'main'], ['add', '.'], ['commit', '-qm', 'init']):
        subprocess.run(['git', *cmd], cwd=backing, check=True, env=env)
    monkeypatch.setenv('MOCK_GITHUB_BACKING', str(backing))
    sys.path.insert(0, str(ROOT / 'evaluation'))
    import mock_github
    s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
    server = uvicorn.Server(uvicorn.Config(mock_github.app, host='127.0.0.1', port=port, log_level='error'))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    for k, v in {'GITHUB_API_URL': f'http://127.0.0.1:{port}', 'GITHUB_TOKEN': 't', 'GITHUB_REPO': 'me/test',
                 'ALLOW_LOCAL_CLONE': '1', 'WORK_DIR': str(tmp_path / 'w'), 'MEMORY_DB': str(tmp_path / 'm.db'),
                 'CHECKPOINT_DB': str(tmp_path / 'c.db'), 'REPORTS_DIR': str(tmp_path / 'r'),
                 'ANALYSIS_TOOLS': 'run_bandit,run_linter', 'HUMAN_REVIEW': 'off'}.items():
        monkeypatch.setenv(k, v)
    for k in ('AOAI_ENDPOINT', 'GITHUB_APP_ID'):
        monkeypatch.delenv(k, raising=False)
    import github_pr_demo
    assert github_pr_demo.main() is True
    states = [st['state'] for sts in mock_github.STATUSES.values() for st in sts]
    assert 'failure' in states and 'success' in states
    server.should_exit = True
