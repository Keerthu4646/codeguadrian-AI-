"""Report Generator + Report Validation Agent (Phase 6B), no Azure needed."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services' / 'report_agent'))
sys.path.insert(0, str(ROOT / 'services' / 'report_validator_agent'))

from report import build_report, write_report          # noqa: E402
from report_validator import validate_report           # noqa: E402

BASE = ROOT / 'evaluation' / 'seeded_repo'


def findings():
    return [
        {'id': 'CG-0001', 'category': 'vulnerability', 'severity': 'critical', 'title': 'SQL injection',
         'file_path': 'app/db/users.py', 'start_line': 9, 'end_line': 9,
         'evidence': 'query = "SELECT * FROM users WHERE name = \'%s\'" % name', 'explanation': 'x',
         'suggested_fix': 'Use parameters', 'cwe': 'CWE-89', 'rule_id': 'bandit:B608'},
        {'id': 'CG-0002', 'category': 'vulnerability', 'severity': 'critical', 'title': 'Hard-coded secret',
         'file_path': 'app/config.py', 'start_line': 8, 'end_line': 8,
         'evidence': 'PAYMENT_API_KEY = "sk_l************************************"', 'explanation': 'x',
         'suggested_fix': 'Key Vault', 'cwe': 'CWE-798', 'rule_id': 'gitleaks:stripe-access-token'},
        {'id': 'CG-0003', 'category': 'code_smell', 'severity': 'info', 'title': 'Unused import',
         'file_path': 'app/reports.py', 'start_line': 2, 'end_line': 2, 'evidence': 'import json',
         'explanation': 'x', 'suggested_fix': 'Remove it', 'rule_id': 'ruff:F401'},
    ]


META = {'repo': 'seeded_repo', 'mode': 'pr', 'scan_id': 't1', 'decision': 'block', 'tools': ['run_bandit']}


def test_good_report_is_approved_and_written(tmp_path):
    report = build_report(findings(), META)
    assert report['executive_summary']['counts_by_severity']['critical'] == 2
    assert sorted(report['recommendations']['fix_first']) == ['CG-0001', 'CG-0002']
    result = validate_report(report, BASE, use_llm=False)
    assert result['status'] == 'approved', result['defects']
    paths = write_report(report, tmp_path)
    assert 'SQL injection' in Path(paths['html']).read_text(encoding='utf-8')
    assert paths['pdf'] and Path(paths['pdf']).stat().st_size > 1000


def test_corrupted_report_is_caught():
    report = build_report(findings(), META)
    report['detailed_findings'].append({**findings()[0], 'id': 'CG-FAKE', 'file_path': 'app/nope.py'})
    report['detailed_findings'].append({**findings()[2], 'id': 'CG-0009', 'start_line': 900, 'end_line': 900})
    report['executive_summary']['total_findings'] = 99
    report['executive_summary']['gate_result'] = 'approve'
    checks = {d['check'] for d in validate_report(report, BASE, use_llm=False)['defects']}
    assert {'file paths exist', 'line numbers in range', 'summary counts match details',
            'gate result matches policy'} <= checks


def test_rebuild_removes_defective_findings_and_recounts():
    bad = findings() + [{**findings()[0], 'id': 'CG-FAKE', 'file_path': 'app/nope.py'}]
    first = build_report(bad, META)
    result = validate_report(first, BASE, use_llm=False)
    assert result['status'] == 'defects'
    second = build_report(bad, META, defects=result['defects'])
    assert validate_report(second, BASE, use_llm=False)['status'] == 'approved'
    assert second['removed_after_report_validation'][0]['id'] == 'CG-FAKE'


def test_explanations_change_text_only():
    from report import Explained, ExplainedBatch, enrich_explanations

    class Fake:
        def invoke(self, _):
            return ExplainedBatch(items=[Explained(id='CG-0001', explanation='User input is put straight into SQL.',
                                                   suggested_fix='Use cursor.execute(sql, (name,)).')])
    f = {**findings()[0], 'explanation': 'SQL', 'suggested_fix': 'See https://bandit.example/b608'}
    out, n = enrich_explanations([f], llm=Fake())
    assert n == 1 and out[0]['explanation'].startswith('User input')
    assert 'bandit.example' in out[0]['suggested_fix']
    assert {k: out[0][k] for k in ('file_path', 'start_line', 'severity', 'evidence')} == \
           {k: f[k] for k in ('file_path', 'start_line', 'severity', 'evidence')}


def test_secrets_are_masked_in_report_and_still_validate():
    pw = {'id': 'CG-0009', 'category': 'vulnerability', 'severity': 'critical',
          'title': "Possible hardcoded password: 'admin123'", 'file_path': 'app/config.py',
          'start_line': 7, 'end_line': 7, 'evidence': 'password = "admin123"', 'explanation': 'x',
          'suggested_fix': 'y', 'cwe': 'CWE-259', 'rule_id': 'bandit:B105'}
    report = build_report([pw], META)
    f = report['detailed_findings'][0]
    assert 'admin123' not in f['evidence'] and 'admin123' not in f['title']
    assert f['evidence'] == 'password = "admi****"'
    assert validate_report(report, BASE, use_llm=False)['status'] == 'approved'


def test_non_secret_strings_are_not_masked():
    report = build_report(findings()[:1], META)
    assert "'%s'" in report['detailed_findings'][0]['evidence']
