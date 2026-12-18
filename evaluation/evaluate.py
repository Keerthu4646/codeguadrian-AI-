"""Section 8.2: score findings against ground_truth.csv (precision, recall, F1).

Usage:
  python evaluate.py                     # runs analysis-mcp's run_bandit directly (tools only)
  python evaluate.py findings.json       # scores a saved list of Finding JSON objects
  python evaluate.py --api http://localhost:18000
                                         # runs a full scan through the running stack and scores
                                         # the findings that survived the Code Validation Agent
Add  --push http://localhost:19091 --version <name>  to send the scores to Prometheus
(Pushgateway); they appear in the Grafana KPI dashboard's Evaluation row.

A finding matches a seeded defect when the file is the same and the line is
within LINE_TOLERANCE lines. Each defect can be matched once.
"""
import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
LINE_TOLERANCE = 2


def load_truth():
    with open(HERE / 'ground_truth.csv', newline='') as fh:
        return list(csv.DictReader(fh))


def load_findings(argv):
    if '--api' in argv:
        import urllib.request
        base = argv[argv.index('--api') + 1].rstrip('/')
        req = urllib.request.Request(f'{base}/scans', method='POST',
                                     data=json.dumps({'repo': 'seeded_repo', 'mode': 'full'}).encode(),
                                     headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())['validated_findings']
    files = [a for a in argv[1:] if a.endswith('.json')]
    if files:
        return json.loads(Path(files[0]).read_text())
    os.environ.setdefault('WORK_DIR', str(HERE))
    sys.path.insert(0, str(HERE.parent / 'mcp_servers' / 'analysis_mcp'))
    from server import run_bandit
    return run_bandit('seeded_repo')


def score(findings, truth):
    unmatched = list(truth)
    tp, fp = [], []
    for f in findings:
        path = f['file_path'].replace('\\', '/')
        hit = next((t for t in unmatched if t['file'] == path
                    and abs(int(t['line']) - f['start_line']) <= LINE_TOLERANCE), None)
        if hit:
            unmatched.remove(hit)
            tp.append((f, hit))
        else:
            fp.append(f)
    precision = len(tp) / len(findings) if findings else 0.0
    recall = len(tp) / len(truth) if truth else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return tp, fp, unmatched, precision, recall, f1


def push(gateway: str, version: str, p: float, r: float, f1: float, vuln_recall: float, fp_rate: float):
    from prometheus_client import CollectorRegistry, Gauge, push_to_gateway
    reg = CollectorRegistry()
    for key, val in (('precision', p), ('recall', r), ('f1', f1),
                     ('vulnerability_recall', vuln_recall), ('false_positive_rate', fp_rate)):
        Gauge(f'codeguardian_eval_{key}', f'Evaluation {key} on the seeded repo',
              ['prompt_version'], registry=reg).labels(version).set(val)
    push_to_gateway(gateway, job='codeguardian_evaluation',
                    grouping_key={'prompt_version': version}, registry=reg)
    print(f'Pushed to {gateway} as version "{version}"')


def main():
    truth = load_truth()
    findings = load_findings(sys.argv)
    tp, fp, missed, p, r, f1 = score(findings, truth)

    found_by_cat = Counter(t['category'] for _, t in tp)
    total_by_cat = Counter(t['category'] for t in truth)
    print(f'Findings reported: {len(findings)}   Seeded defects: {len(truth)}\n')
    print(f'{"Category":<15}{"Found":>7}{"Seeded":>8}{"Recall":>9}')
    for cat in ('vulnerability', 'bug', 'code_smell'):
        n, d = found_by_cat[cat], total_by_cat[cat]
        print(f'{cat:<15}{n:>7}{d:>8}{(n / d if d else 0):>9.0%}')
    print(f'\nPrecision {p:.0%}   Recall {r:.0%}   F1 {f1:.2f}')
    print('Targets: recall >= 80% (vulnerabilities >= 90%), precision >= 80%\n')
    if fp:
        print('False positives:')
        for f in fp:
            print(f"  {f['file_path']}:{f['start_line']}  {f.get('rule_id')}  {f['title']}")
    if missed:
        print('Missed:')
        for t in missed:
            print(f"  {t['id']:<9}{t['file']}:{t['line']}  {t['description']}")
    if '--push' in sys.argv:
        version = sys.argv[sys.argv.index('--version') + 1] if '--version' in sys.argv else 'v1'
        vd = total_by_cat['vulnerability']
        push(sys.argv[sys.argv.index('--push') + 1], version, p, r, f1,
             found_by_cat['vulnerability'] / vd if vd else 0.0,
             len(fp) / len(findings) if findings else 0.0)


if __name__ == '__main__':
    main()
