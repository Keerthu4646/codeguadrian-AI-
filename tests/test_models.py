from common.models import Finding, Severity
from services.pr_gate_agent.policy import decide


def sample(sev='critical'):
    return Finding(id='CG-0007', category='vulnerability', severity=sev,
                   title='SQL injection through string-formatted query',
                   file_path='app/db/users.py', start_line=42, end_line=47,
                   evidence="query = \"SELECT * FROM users WHERE name = '%s'\" % name",
                   explanation='User input concatenated into SQL.', cwe='CWE-89',
                   suggested_fix='Use a parameterised query.')


def test_finding_validates():
    assert sample().severity == Severity.CRITICAL


def test_gate_blocks_critical():
    assert decide([sample()]) == 'BLOCK'


def test_gate_warns_minor():
    assert decide([sample('minor')]) == 'APPROVE_WITH_WARNINGS'


def test_gate_fails_closed():
    assert decide([], scan_ok=False) == 'BLOCK'
