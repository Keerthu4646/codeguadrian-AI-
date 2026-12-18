"""Build, validate and write the sample reports for the seeded repository (deliverable 2).

Usage (after `python evaluation\\evaluate.py --llm --save`):
  python evaluation\\make_report.py              # uses findings_llm.json (or findings_tools.json)
  python evaluation\\make_report.py --corrupt    # Phase 6B checkpoint: fake path + wrong count must be caught
Output: evaluation\\reports\\report.html, report.pdf, report.json
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'services' / 'report_agent'))
sys.path.insert(0, str(ROOT / 'services' / 'report_validator_agent'))

from report import build_report, enrich_explanations, write_report    # noqa: E402
from report_validator import expected_decision, validate_report       # noqa: E402


def main():
    src = next((HERE / n for n in ('findings_llm.json', 'findings_tools.json') if (HERE / n).exists()), None)
    if not src:
        sys.exit('Run first:  python evaluation\\evaluate.py --llm --save')
    findings = json.loads(src.read_text())
    rejected_file = HERE / 'rejected_llm.json'
    rejected = json.loads(rejected_file.read_text()) if rejected_file.exists() else []
    meta = {'repo': 'seeded_repo', 'ref': 'main', 'mode': 'pr', 'scan_id': 'seeded-sample',
            'tools': ['bandit', 'ruff', 'pip-audit', 'gitleaks'],
            'model': os.environ.get('CHAT_DEPLOYMENT') if 'llm' in src.name else None,
            'files_scanned': sum(1 for _ in (HERE / 'seeded_repo').rglob('*.py')),
            'decision': expected_decision(findings)}
    print(f'Using {src.name}: {len(findings)} findings, {len(rejected)} rejected by validation')

    if os.environ.get('AOAI_ENDPOINT') and '--no-explain' not in sys.argv:
        print('Writing plain-language explanations and fixes for tool findings...')
        findings, n = enrich_explanations(findings)
        print(f'  improved {n} findings')
    sys.path.insert(0, str(ROOT / 'rag'))
    from retrieve import available, cite
    if available():
        findings = cite(findings)
        meta['knowledge_sources'] = sorted({r for f in findings for r in f.get('references', [])})
        print(f"  cited knowledge sources for {sum(1 for f in findings if f.get('references'))} findings")
    report = build_report(findings, meta, rejected)
    if '--corrupt' in sys.argv:
        report['detailed_findings'].append({**findings[0], 'id': 'CG-FAKE', 'file_path': 'app/does_not_exist.py'})
        report['executive_summary']['total_findings'] += 3
        print('Corrupted the report: added a finding in a non-existent file and a wrong total.')

    for attempt in (1, 2, 3):
        result = validate_report(report, HERE / 'seeded_repo')
        print(f"Report validation attempt {attempt}: {result['status']} ({len(result['checks'])} checks)")
        for d in result['defects']:
            print(f"  DEFECT [{d['check']}] {d['message']}")
        for a in result['advisories']:
            print(f"  note: {a['message']}")
        if result['status'] == 'approved':
            break
        report = build_report(findings, meta, rejected, defects=result['defects'])
    else:
        sys.exit('Report validation failed after retries - not published (fail closed).')

    report['validation_record'] = {**result, 'attempt': attempt}
    paths = write_report(report, HERE / 'reports')
    print('Written:', ', '.join(Path(p).name for p in paths.values() if p), '->', HERE / 'reports')


if __name__ == '__main__':
    main()
