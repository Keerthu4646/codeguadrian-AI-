"""Scanner agent logic tested with a fake LLM (no Azure needed)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services' / 'scanner_agent'))

from agent import FileReview, LLMFinding, ScannerAgent, rank_files, verify   # noqa: E402

BASE = ROOT / 'evaluation' / 'seeded_repo'


def finding(**kw):
    base = dict(category='bug', severity='major', title='t', start_line=1, end_line=1,
                evidence='x', explanation='e', cwe=None, suggested_fix='f')
    base.update(kw)
    return LLMFinding(**base)


class FakeLLM:
    """Returns canned findings for orders.py, nothing for other files."""
    def __init__(self):
        self.prompts = []

    def invoke(self, messages):
        prompt = messages[-1][1]
        self.prompts.append(prompt)
        if 'File: app/orders.py' not in prompt:
            return FileReview(findings=[])
        return FileReview(findings=[
            # real off-by-one, line number slightly wrong -> corrected to 14
            finding(start_line=13, end_line=13, evidence='for i in range(len(prices) + 1):',
                    title='Off-by-one in loop', cwe='CWE-193'),
            # real None dereference
            finding(start_line=9, end_line=9, evidence='return customer["name"].upper()', cwe='CWE-476'),
            # hallucinated code -> must be rejected
            finding(start_line=5, end_line=5, evidence='eval(user_input)', category='vulnerability'),
            # duplicate of the Ruff B006 tool finding on line 29 -> dropped
            finding(start_line=29, end_line=29, evidence='def add_item(item, basket=[]):'),
        ])


def tool_b006():
    return [{'id': 'RUF-0001', 'category': 'bug', 'severity': 'major', 'title': 'Mutable default',
             'file_path': 'app/orders.py', 'start_line': 29, 'end_line': 29,
             'evidence': 'def add_item(item, basket=[]):', 'explanation': 'x',
             'rule_id': 'ruff:B006', 'suggested_fix': 'y'}]


def test_ranking_puts_risky_files_first():
    top = [p.name for p in rank_files(BASE)[:4]]
    assert 'users.py' in top and 'shell.py' in top


def test_verify_rejects_invented_code():
    lines = (BASE / 'app' / 'orders.py').read_text().splitlines()
    assert verify(finding(evidence='eval(user_input)', start_line=5), lines) is None


def test_agent_keeps_real_findings_and_drops_fakes_and_duplicates():
    agent = ScannerAgent(llm=FakeLLM())
    merged = agent.scan(BASE, tool_b006())
    llm = [f for f in merged if f['rule_id'] == 'llm:scanner']
    assert {(f['file_path'], f['start_line']) for f in llm} == {('app/orders.py', 14), ('app/orders.py', 9)}
    assert agent.stats['rejected_unverified'] == 1
    assert agent.stats['duplicates_of_tools'] == 1
    assert any(f['rule_id'] == 'ruff:B006' for f in merged)


def test_prompt_marks_file_as_data_and_lists_tool_findings():
    fake = FakeLLM()
    ScannerAgent(llm=fake).scan(BASE, tool_b006())
    orders_prompt = next(p for p in fake.prompts if 'File: app/orders.py' in p)
    assert '<file>' in orders_prompt and 'ruff:B006' in orders_prompt
    assert '14:     for i in range(len(prices) + 1):' in orders_prompt


def test_adjacent_different_issues_are_not_duplicates():
    from agent import merge
    password = {'file_path': 'app/config.py', 'category': 'vulnerability', 'start_line': 7, 'end_line': 7,
                'severity': 'critical', 'rule_id': 'bandit:B105'}
    api_key = {'file_path': 'app/config.py', 'category': 'vulnerability', 'start_line': 8, 'end_line': 8,
               'severity': 'critical', 'rule_id': 'llm:scanner'}
    assert len(merge([password], [api_key])) == 2


def test_evidence_is_capped_at_eight_lines():
    lines = (BASE / 'app' / 'reports.py').read_text().splitlines()
    start, end, evidence = verify(finding(start_line=53, end_line=66, evidence='def yearly_totals(rows):'), lines)
    assert end - start + 1 <= 8 and len(evidence.splitlines()) <= 8
