"""Unit tests for the agent logic added in Phases 6, 7 and 13 (no network needed)."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(service: str):
    path = ROOT / 'services' / service / 'main.py'
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(f'{service}_main', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sys.path.remove(str(path.parent))
    return mod


def finding(rule='bandit:B105', sev='critical', path='app/config.py', title='Possible hardcoded password'):
    return {'id': 'BAN-0001', 'category': 'vulnerability', 'severity': sev, 'title': title,
            'file_path': path, 'start_line': 7, 'end_line': 7, 'evidence': 'password = "x"',
            'explanation': 'x', 'rule_id': rule, 'cwe': 'CWE-259', 'suggested_fix': 'x'}


def test_validator_rejects_missing_evidence_and_advisory_rules(monkeypatch):
    v = load('validator_agent')
    monkeypatch.setattr(v, 'evidence_ok', lambda repo, f: f['id'] != 'GONE')
    out = v.handle({'repo': 'r', 'candidate_findings': [
        finding(), dict(finding(), id='GONE'), finding(rule='bandit:B404', sev='minor')]})
    assert [f['id'] for f in out['validated_findings']] == ['BAN-0001']
    assert {r['reason'] for r in out['rejected_findings']} == {
        'evidence not found at stated lines', 'advisory rule, not exploitable on its own'}


def test_validator_applies_memory_suppression(monkeypatch):
    v = load('validator_agent')
    monkeypatch.setattr(v, 'evidence_ok', lambda repo, f: True)
    rule = {'title': 'Possible hardcoded password', 'file_pattern': 'tests/fixtures/*',
            'decided_by': 'lead', 'reason': 'fake key', 'created_at': 'today'}
    out = v.handle({'repo': 'r', 'suppressions': [rule], 'candidate_findings': [
        finding(path='tests/fixtures/keys.py'), finding(path='app/config.py')]})
    assert len(out['validated_findings']) == 1 and len(out['suppressed_findings']) == 1
    assert out['suppressed_findings'][0]['suppressed_by'] == 'lead'


def test_report_validator_catches_wrong_counts():
    rv = load('report_validator_agent')
    good = {'findings': [finding()], 'summary': {'critical': 1}, 'markdown': '# r'}
    assert rv.check(good) == []
    assert rv.check(dict(good, summary={'critical': 2})) == ['severity counts do not match the findings']
