"""Phase 7 memory (SQLite backend)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common.memory import SqliteMemory, apply_feedback, fingerprint, tag_changes   # noqa: E402


def f(line, evidence, rule='bandit:B608', title='t'):
    return {'file_path': 'app/db/users.py', 'start_line': line, 'end_line': line, 'evidence': evidence,
            'rule_id': rule, 'category': 'vulnerability', 'severity': 'critical', 'title': title}


def test_fingerprint_ignores_line_numbers_titles_and_masking():
    a = f(9, 'query = "SELECT * FROM users WHERE name = \'%s\'" % name')
    b = f(12, 'query  =  "SELECT * FROM users WHERE name = \'%s\'" % name')
    assert fingerprint(a) == fingerprint(b)
    assert fingerprint(f(1, 'x', rule='llm:scanner', title='One')) == \
        fingerprint(f(1, 'x', rule='llm:scanner', title='Two'))
    assert fingerprint(f(1, 'password = "admin123"')) == fingerprint(f(1, 'password = "admi****"'))
    assert fingerprint(a) != fingerprint(f(9, 'conn.execute(f"DELETE FROM users WHERE id = {user_id}")'))


def test_second_scan_marks_existing_and_fixed(tmp_path):
    mem = SqliteMemory(tmp_path / 'm.db')
    sqli, other = f(9, 'query = "x" % name'), f(17, 'conn.execute(f"DELETE {user_id}")')
    tagged, fixed = tag_changes([sqli, other], mem.open_findings('r'))
    assert [t['change'] for t in tagged] == ['new', 'new'] and fixed == []
    mem.save_findings('r', 's1', tagged, [])
    tagged, fixed = tag_changes([sqli], mem.open_findings('r'))           # 'other' was fixed in the code
    assert tagged[0]['change'] == 'existing' and len(fixed) == 1
    mem.save_findings('r', 's2', tagged, [x['fingerprint'] for x in fixed])
    assert {x['memory_status'] for x in mem.all_findings('r')} == {'open', 'fixed'}


def test_false_positive_feedback_suppresses_with_audit_trail(tmp_path):
    mem = SqliteMemory(tmp_path / 'm.db')
    sqli = f(9, 'query = "x" % name')
    mem.add_feedback('r', fingerprint(sqli), 'false_positive', 'priya', 'input is a fixed enum')
    active, suppressed = apply_feedback([sqli], mem.feedback('r'))
    assert active == [] and suppressed[0]['suppressed_by']['user'] == 'priya'
    mem.add_feedback('r', fingerprint(sqli), 'fixed', 'priya')
    active, suppressed = apply_feedback([sqli], mem.feedback('r'))
    assert active[0]['reopened'] and suppressed == []


def test_hidden_findings_are_not_counted_as_fixed(tmp_path):
    mem = SqliteMemory(tmp_path / 'm.db')
    a, b = f(9, 'query = "x" % name'), f(17, 'conn.execute(f"DELETE {user_id}")')
    tagged, _ = tag_changes([a, b], {})
    mem.save_findings('r', 's1', tagged, [])
    _, fixed = tag_changes([a], mem.open_findings('r'), still_present=[b])   # b suppressed, not fixed
    assert fixed == []
