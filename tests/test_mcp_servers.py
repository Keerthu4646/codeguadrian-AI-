"""Phase 3: repo-mcp and github-mcp tools."""
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, folder):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, ROOT / 'mcp_servers' / folder / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / 'mcp_servers' / folder))
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def repo_mcp(tmp_path, monkeypatch):
    src = tmp_path / 'src'
    (src / 'app').mkdir(parents=True)
    (src / 'app' / 'a.py').write_text('import os\nos.system("ls " + x)\n')
    for cmd in (['init', '-q'], ['add', '.'], ['-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'init']):
        subprocess.run(['git', *cmd], cwd=src, check=True)
    monkeypatch.setenv('WORK_DIR', str(tmp_path / 'work'))
    monkeypatch.setenv('ALLOW_LOCAL_CLONE', '1')
    mod = _load('server', 'repo_mcp')
    return mod, src


def test_repo_mcp_clone_list_read_search_hash(repo_mcp):
    mod, src = repo_mcp
    name = mod.clone_repo(str(src), name='demo')
    assert mod.list_files(name) == ['app/a.py']
    assert mod.read_file(name, 'app/a.py', 2, 2) == '2: os.system("ls " + x)'
    assert mod.search_code(name, r'os\.system')[0]['line'] == 2
    assert len(mod.get_file_hash(name, 'app/a.py')) == 64


def test_repo_mcp_rejects_traversal_and_non_https(repo_mcp):
    mod, _ = repo_mcp
    with pytest.raises(ValueError):
        mod.read_file('..', 'etc/passwd')
    with pytest.raises(ValueError):
        mod.clone_repo('git@github.com:x/y.git')


def _free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


@pytest.fixture(scope='module')
def mock_github():
    import uvicorn
    sys.path.insert(0, str(ROOT / 'evaluation'))
    import mock_github
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(mock_github.app, host='127.0.0.1', port=port, log_level='error'))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    yield f'http://127.0.0.1:{port}', mock_github
    server.should_exit = True


def test_github_client_status_review_and_own_pr_fallback(mock_github, monkeypatch):
    url, mock = mock_github
    monkeypatch.setenv('GITHUB_API_URL', url)
    monkeypatch.setenv('GITHUB_TOKEN', 'test')
    monkeypatch.delenv('GITHUB_APP_ID', raising=False)
    gh = _load('github_client', 'github_mcp')
    mock.PRS[('o/r', 7)] = {'head_sha': 'abc', 'clone_url': '/x', 'files': ['app/a.py'], 'diff': '+x',
                            'author': 'codeguardian-bot'}
    assert gh.get_pr('o/r', 7)['head_sha'] == 'abc'
    assert gh.get_pr_files('o/r', 7)[0]['filename'] == 'app/a.py'
    assert gh.get_pr_diff('o/r', 7) == '+x'
    handle = gh.start_check('o/r', 'abc')
    gh.publish_result('o/r', handle, False, 'Blocked: 1 critical', 'summary')
    assert gh.get_status('o/r', 'abc')['state'] == 'failure'
    out = gh.submit_review('o/r', 7, 'REQUEST_CHANGES', 'please fix')      # own PR -> comment
    assert out.get('fallback') == 'comment'
