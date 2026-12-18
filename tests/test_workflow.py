"""Phase 8: LangGraph workflow - retry, fail closed, human review, unreachable agent (tools only)."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope='module')
def orch():
    tmp = Path(tempfile.mkdtemp())
    saved = dict(os.environ)
    for k in ('AOAI_ENDPOINT', 'AOAI_API_KEY', 'SCANNER_A2A_URL', 'VALIDATOR_A2A_URL', 'REPORT_A2A_URL',
              'REPORT_VALIDATOR_A2A_URL', 'PRGATE_A2A_URL', 'ANALYSIS_MCP_URL', 'REPO_MCP_URL'):
        os.environ.pop(k, None)
    os.environ.update({'MEMORY_DB': str(tmp / 'm.db'), 'CHECKPOINT_DB': str(tmp / 'c.db'),
                       'REPORTS_DIR': str(tmp / 'r'), 'WORK_DIR': str(ROOT / 'evaluation'),
                       'ANALYSIS_TOOLS': 'run_bandit,run_linter', 'ANALYSIS_WORK_DIR': str(tmp / 'an')})
    import common.memory as cm
    cm._MEMORY = None
    from common.orchestrator import load
    yield load()
    os.environ.clear()
    os.environ.update(saved)
    cm._MEMORY = None


def test_report_retry_then_fail_closed(orch):
    once = orch.run_scan({'repo': 'seeded_repo', 'mode': 'full', 'corrupt_report': 'once'})
    assert once['report_status'] == 'approved' and once['retry_count'] == 1
    always = orch.run_scan({'repo': 'seeded_repo', 'mode': 'pr', 'corrupt_report': 'always'})
    assert always['report_status'] == 'failed' and always['decision'] == 'block'


def test_blocked_pr_pauses_and_override_needs_reason(orch):
    r = orch.run_scan({'repo': 'seeded_repo', 'mode': 'pr'})
    assert r['decision'] == 'block' and r['awaiting_review']
    with pytest.raises(Exception):
        orch.override(r['scan_id'], orch.Override(approve=True, user='lead', reason=' '))
    o = orch.override(r['scan_id'], orch.Override(approve=True, user='lead', reason='hotfix SEC-1'))
    assert o['decision'] == 'approve_override' and o['override']['applied']


def test_unreachable_agent_blocks(orch, monkeypatch):
    monkeypatch.setenv('REPORT_VALIDATOR_A2A_URL', 'http://127.0.0.1:9')     # nothing listens there
    monkeypatch.setenv('A2A_TIMEOUT_SECONDS', '3')
    r = orch.run_scan({'repo': 'seeded_repo', 'mode': 'pr'})
    assert r['decision'] == 'block' and r['report_status'] == 'failed'
    assert any('report-validator-agent' in e for e in r['errors'])


def test_fan_out_with_llm_duplicate_of_tool_finding(orch, monkeypatch):
    """Regression: an LLM finding that duplicates a tool finding must be merged, not crash the scan."""
    import graph
    dup = {'category': 'vulnerability', 'severity': 'critical', 'title': 'SQL injection', 'file_path': 'app/db/users.py',
           'start_line': 9, 'end_line': 9, 'evidence': 'query = "SELECT', 'explanation': 'x', 'rule_id': 'llm:scanner',
           'suggested_fix': 'y'}
    monkeypatch.setenv('AOAI_ENDPOINT', 'http://unused')
    monkeypatch.setenv('VALIDATOR_LLM', 'off')
    monkeypatch.setenv('REPORT_EXPLAIN_LLM', 'off')
    monkeypatch.setenv('REPORT_VALIDATOR_LLM', 'off')
    real = graph.run_skill

    def fake(agent, skill, payload, scan_id):
        if agent == 'scanner':
            return {'findings': [dup], 'stats': {'files_reviewed': 1, 'llm_findings': 1, 'tokens': 5, 'errors': []}}
        return real(agent, skill, payload, scan_id)
    monkeypatch.setattr(graph, 'run_skill', fake)
    r = orch.run_scan({'repo': 'seeded_repo', 'mode': 'pr'})
    assert r['report_status'] == 'approved' and r['scanner']['duplicates_of_tools'] >= 1
