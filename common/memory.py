"""Long-term memory (Phase 7, section 4.5).

Stores, per repository:
  findings - every validated finding with a stable fingerprint and its status (open / fixed)
  feedback - developer decisions: false_positive, accepted_risk, fixed (who, when, why)
  runs     - one record per scan (decision, counts)
  overrides - reviewer overrides of a blocked PR (Phase 10)

Backends: SQLite file (default, MEMORY_DB=memory.db) or Azure Cosmos DB (COSMOS_ENDPOINT set;
containers partitioned by /repo). Both expose the same methods.

Fingerprint = rule + category + file + the first evidence line with whitespace normalised and
secrets masked. Line numbers are NOT part of it, so a finding keeps its identity when code above it moves.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DECISIONS = {'false_positive', 'accepted_risk', 'fixed'}
SUPPRESSING = {'false_positive', 'accepted_risk'}
DEFAULT_DB = Path(__file__).resolve().parents[1] / 'memory.db'


def now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _first_line(evidence: str) -> str:
    line = next((l for l in str(evidence or '').splitlines() if l.strip()), '')
    line = re.sub(r'\s+', ' ', line).strip()
    return re.sub(r'(["\'])([^"\'\s]{4})[^"\'\s]*\1', r'\1\2****\1', line)   # same value masked or not


def fingerprint(f: dict) -> str:
    rule = str(f.get('rule_id') or '')
    if rule.startswith('llm:'):
        rule = 'llm'                                    # LLM titles vary between runs; rule + category do not
    key = '|'.join([rule, str(f.get('category')), str(f.get('file_path')), _first_line(f.get('evidence'))])
    return hashlib.sha256(key.encode()).hexdigest()[:20]


class SqliteMemory:
    def __init__(self, path: str | Path | None = None):
        self.path = str(path or os.environ.get('MEMORY_DB') or DEFAULT_DB)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS findings (repo TEXT, fingerprint TEXT, status TEXT, first_seen TEXT,
                last_seen TEXT, last_scan TEXT, data TEXT, PRIMARY KEY (repo, fingerprint));
            CREATE TABLE IF NOT EXISTS feedback (repo TEXT, fingerprint TEXT, decision TEXT, user TEXT,
                reason TEXT, at TEXT, PRIMARY KEY (repo, fingerprint));
            CREATE TABLE IF NOT EXISTS runs (scan_id TEXT PRIMARY KEY, repo TEXT, at TEXT, data TEXT);
            CREATE TABLE IF NOT EXISTS overrides (scan_id TEXT PRIMARY KEY, repo TEXT, at TEXT, data TEXT);''')

    # findings
    def open_findings(self, repo: str) -> dict[str, dict]:
        rows = self.db.execute("SELECT fingerprint, data FROM findings WHERE repo=? AND status='open'", (repo,))
        return {fp: json.loads(d) for fp, d in rows}

    def all_findings(self, repo: str) -> list[dict]:
        rows = self.db.execute('SELECT fingerprint, status, first_seen, last_seen, data FROM findings WHERE repo=?',
                               (repo,))
        return [{**json.loads(d), 'fingerprint': fp, 'memory_status': st, 'first_seen': fs, 'last_seen': ls}
                for fp, st, fs, ls, d in rows]

    def save_findings(self, repo: str, scan_id: str, current: list[dict], fixed: list[str]):
        ts = now()
        for f in current:
            fp = f['fingerprint']
            row = self.db.execute('SELECT first_seen FROM findings WHERE repo=? AND fingerprint=?', (repo, fp)).fetchone()
            self.db.execute('INSERT OR REPLACE INTO findings VALUES (?,?,?,?,?,?,?)',
                            (repo, fp, 'open', row[0] if row else ts, ts, scan_id, json.dumps(f)))
        for fp in fixed:
            self.db.execute("UPDATE findings SET status='fixed', last_scan=? WHERE repo=? AND fingerprint=?",
                            (scan_id, repo, fp))
        self.db.commit()

    # feedback
    def add_feedback(self, repo, fp, decision, user, reason=''):
        if decision not in DECISIONS:
            raise ValueError(f'decision must be one of {sorted(DECISIONS)}')
        item = {'repo': repo, 'fingerprint': fp, 'decision': decision, 'user': user, 'reason': reason, 'at': now()}
        self.db.execute('INSERT OR REPLACE INTO feedback VALUES (?,?,?,?,?,?)', tuple(item.values()))
        self.db.commit()
        return item

    def feedback(self, repo: str) -> dict[str, dict]:
        rows = self.db.execute('SELECT fingerprint, decision, user, reason, at FROM feedback WHERE repo=?', (repo,))
        return {fp: {'decision': d, 'user': u, 'reason': r, 'at': a} for fp, d, u, r, a in rows}

    # runs and overrides
    def save_run(self, scan_id, repo, data):
        self.db.execute('INSERT OR REPLACE INTO runs VALUES (?,?,?,?)', (scan_id, repo, now(), json.dumps(data)))
        self.db.commit()

    def runs(self, repo):
        rows = self.db.execute('SELECT scan_id, at, data FROM runs WHERE repo=? ORDER BY at', (repo,))
        return [{'scan_id': s, 'at': a, **json.loads(d)} for s, a, d in rows]

    def repos(self):
        return [r for (r,) in self.db.execute('SELECT DISTINCT repo FROM runs ORDER BY repo')]

    def save_override(self, scan_id, repo, data):
        self.db.execute('INSERT OR REPLACE INTO overrides VALUES (?,?,?,?)', (scan_id, repo, now(), json.dumps(data)))
        self.db.commit()

    def reset(self, repo):
        for t in ('findings', 'feedback', 'runs', 'overrides'):
            self.db.execute(f'DELETE FROM {t} WHERE repo=?', (repo,))
        self.db.commit()


class CosmosMemory:
    """Same interface on Azure Cosmos DB (NoSQL API). Containers partitioned by /repo."""
    def __init__(self):
        from azure.cosmos import CosmosClient, PartitionKey
        key = os.environ.get('COSMOS_KEY')
        if key:
            client = CosmosClient(os.environ['COSMOS_ENDPOINT'], credential=key)
        else:
            from azure.identity import DefaultAzureCredential
            client = CosmosClient(os.environ['COSMOS_ENDPOINT'], credential=DefaultAzureCredential())
        db = client.create_database_if_not_exists(os.environ.get('COSMOS_DB', 'codeguardian'))
        self.c = {name: db.create_container_if_not_exists(id=name, partition_key=PartitionKey(path='/repo'))
                  for name in ('findings', 'feedback', 'runs', 'overrides')}

    def _q(self, container, repo, where=''):
        return list(self.c[container].query_items(f'SELECT * FROM c WHERE c.repo = @r {where}',
                                                  parameters=[{'name': '@r', 'value': repo}], partition_key=repo))

    def open_findings(self, repo):
        return {i['fingerprint']: i['data'] for i in self._q('findings', repo, "AND c.status = 'open'")}

    def all_findings(self, repo):
        return [{**i['data'], 'fingerprint': i['fingerprint'], 'memory_status': i['status'],
                 'first_seen': i['first_seen'], 'last_seen': i['last_seen']} for i in self._q('findings', repo)]

    def save_findings(self, repo, scan_id, current, fixed):
        ts = now()
        existing = {i['fingerprint']: i for i in self._q('findings', repo)}
        for f in current:
            old = existing.get(f['fingerprint'], {})
            self.c['findings'].upsert_item({'id': f['fingerprint'], 'repo': repo, 'fingerprint': f['fingerprint'],
                                            'status': 'open', 'first_seen': old.get('first_seen', ts),
                                            'last_seen': ts, 'last_scan': scan_id, 'data': f})
        for fp in fixed:
            if fp in existing:
                self.c['findings'].upsert_item({**existing[fp], 'status': 'fixed', 'last_scan': scan_id})

    def add_feedback(self, repo, fp, decision, user, reason=''):
        if decision not in DECISIONS:
            raise ValueError(f'decision must be one of {sorted(DECISIONS)}')
        item = {'id': fp, 'repo': repo, 'fingerprint': fp, 'decision': decision, 'user': user,
                'reason': reason, 'at': now()}
        self.c['feedback'].upsert_item(item)
        return item

    def feedback(self, repo):
        return {i['fingerprint']: {k: i[k] for k in ('decision', 'user', 'reason', 'at')}
                for i in self._q('feedback', repo)}

    def save_run(self, scan_id, repo, data):
        self.c['runs'].upsert_item({'id': scan_id, 'repo': repo, 'at': now(), **data})

    def runs(self, repo):
        return sorted(self._q('runs', repo), key=lambda r: r['at'])

    def repos(self):
        return sorted({i['repo'] for i in self.c['runs'].query_items('SELECT c.repo FROM c',
                                                                       enable_cross_partition_query=True)})

    def save_override(self, scan_id, repo, data):
        self.c['overrides'].upsert_item({'id': scan_id, 'repo': repo, 'at': now(), **data})

    def reset(self, repo):
        for name, container in self.c.items():
            for i in self._q(name, repo):
                container.delete_item(i['id'], partition_key=repo)


_MEMORY = None


def get_memory():
    global _MEMORY
    if _MEMORY is None:
        _MEMORY = CosmosMemory() if os.environ.get('COSMOS_ENDPOINT') else SqliteMemory()
    return _MEMORY


# ------------------------------------------------------------------ operations used by the agents
def apply_feedback(findings: list[dict], feedback: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """Split findings into (active, suppressed) using developer feedback. 'fixed' feedback does not
    suppress: if a finding marked fixed appears again it is reported as reopened."""
    active, suppressed = [], []
    for f in findings:
        f = {**f, 'fingerprint': f.get('fingerprint') or fingerprint(f)}
        fb = feedback.get(f['fingerprint'])
        if fb and fb['decision'] in SUPPRESSING:
            suppressed.append({**f, 'suppressed_by': fb})
        else:
            if fb and fb['decision'] == 'fixed':
                f['reopened'] = True
            active.append(f)
    return active, suppressed


def tag_changes(findings: list[dict], previous_open: dict[str, dict],
                still_present: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """Mark each finding new or existing; return (tagged findings, findings fixed since the last scan).
    still_present: findings that are hidden (suppressed by feedback, rejected by validation) but still in
    the code - they are not counted as fixed."""
    tagged = []
    for f in findings:
        f = {**f, 'fingerprint': f.get('fingerprint') or fingerprint(f)}
        f['change'] = 'existing' if f['fingerprint'] in previous_open else 'new'
        tagged.append(f)
    current = {f['fingerprint'] for f in tagged}
    current |= {x.get('fingerprint') or fingerprint(x) for x in still_present or []}
    fixed = [{**d, 'fingerprint': fp, 'change': 'fixed'} for fp, d in previous_open.items() if fp not in current]
    return tagged, fixed
