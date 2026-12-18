import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ['WORK_DIR'] = str(ROOT / 'evaluation')
sys.path.insert(0, str(ROOT / 'mcp_servers' / 'analysis_mcp'))

from server import run_bandit          # noqa: E402
from common.models import Finding      # noqa: E402


def test_bandit_finds_seeded_issues():
    findings = [Finding(**f) for f in run_bandit('seeded_repo')]
    rules = {f.rule_id for f in findings}
    assert 'bandit:B105' in rules      # hard-coded password
    assert 'bandit:B608' in rules      # SQL injection


def test_seeded_issues_are_critical_with_real_evidence():
    by_rule = {f['rule_id']: f for f in run_bandit('seeded_repo')}
    assert by_rule['bandit:B105']['severity'] == 'critical'
    assert by_rule['bandit:B608']['severity'] == 'critical'
    assert by_rule['bandit:B105']['evidence'].startswith('password = "admin123"')
