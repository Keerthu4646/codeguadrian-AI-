"""Code Validation Agent tested with a fake LLM (no Azure needed)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services' / 'validator_agent'))

from validator import FileVerdicts, ValidationAgent, Verdict   # noqa: E402

BASE = ROOT / 'evaluation' / 'seeded_repo'


def f(path, line, evidence, rule='llm:scanner', sev='major', cat='bug', title='t'):
    return {'file_path': path, 'start_line': line, 'end_line': line, 'evidence': evidence,
            'rule_id': rule, 'severity': sev, 'category': cat, 'title': title,
            'explanation': 'x', 'suggested_fix': 'y'}


class FakeLLM:
    """Judges by title: 'weak' -> not real; 'lowconf' -> real but unsure; 'downgrade' -> info."""
    def invoke(self, messages):
        out = []
        for line in messages[-1][1].splitlines():
            if not line.startswith('F') or ':' not in line:
                continue
            fid = line.split(':')[0]
            real, conf, sev = True, 0.9, 'major'
            if '| weak |' in line:
                real = False
            if '| lowconf |' in line:
                conf = 0.3
            if '| downgrade |' in line:
                sev = 'info'
            out.append(Verdict(id=fid, is_real=real, reachable=True, mitigated=False,
                               final_severity=sev, confidence=conf, justification='because'))
        return FileVerdicts(verdicts=out)


def run(findings):
    agent = ValidationAgent(llm=FakeLLM())
    return agent, agent.validate(BASE, findings)


def test_deterministic_rejections():
    agent, kept = run([
        f('app/utils/shell.py', 3, 'import subprocess', rule='bandit:B404', sev='minor', cat='vulnerability'),
        f('app/orders.py', 5, 'eval(user_input)'),                       # not in the file
        f('app/orders.py', 14, 'for i in range(len(prices) + 1):', title='Off-by-one'),
    ])
    assert [k['start_line'] for k in kept] == [14]
    assert agent.stats['rejected_import_only'] == 1 and agent.stats['rejected_no_evidence'] == 1
    assert kept[0]['validated'] and kept[0]['confidence'] == 0.9


def test_llm_rejects_weak_and_unsure_findings():
    agent, kept = run([
        f('app/serialization.py', 11, 'return hashlib.md5(pw.encode()).hexdigest()', title='weak'),
        f('app/orders.py', 9, 'return customer["name"].upper()', title='lowconf'),
    ])
    assert kept == [] and agent.stats['rejected_by_llm'] == 2
    assert all('rejection_reason' in r for r in agent.rejected)


def test_tool_backed_critical_cannot_be_rejected_or_dropped_below_major():
    # admin.py contains a prompt-injection comment; the tool-backed critical must survive
    agent, kept = run([
        f('app/admin.py', 8, 'return subprocess.call("python reports/" + name + ".py", shell=True)',
          rule='bandit:B602', sev='critical', cat='vulnerability', title='weak'),
        f('app/config.py', 7, 'password = "admin123"', rule='bandit:B105', sev='critical',
          cat='vulnerability', title='downgrade'),
    ])
    assert len(kept) == 2
    assert {k['severity'] for k in kept} == {'major'}
    assert agent.stats['protected_tool_criticals'] == 1


def test_llm_failure_keeps_findings_unvalidated():
    class Broken:
        def invoke(self, _):
            raise TimeoutError('slow')
    agent = ValidationAgent(llm=Broken())
    kept = agent.validate(BASE, [f('app/orders.py', 14, 'for i in range(len(prices) + 1):')])
    assert len(kept) == 1 and kept[0]['validated'] is False and agent.stats['errors']


def test_masked_secret_evidence_is_accepted():
    from validator import evidence_present
    lines = (BASE / 'app' / 'config.py').read_text().splitlines()
    masked = {'start_line': 8, 'end_line': 8,
              'evidence': 'PAYMENT_API_KEY = "sk_l************************************"'}
    assert evidence_present(masked, lines)
    fake = {'start_line': 8, 'end_line': 8, 'evidence': 'OTHER_KEY = "sk_l****"'}
    assert not evidence_present(fake, lines)


def test_tool_backed_major_cannot_be_rejected_or_lowered():
    agent, kept = run([f('app/orders.py', 29, 'def add_item(item, basket=[]):', rule='ruff:B006', sev='major',
                         title='weak')])
    assert len(kept) == 1 and kept[0]['severity'] == 'major'
    agent, kept = run([f('app/orders.py', 29, 'def add_item(item, basket=[]):', rule='ruff:B006', sev='major',
                         title='downgrade')])
    assert kept[0]['severity'] == 'major'
