"""Report Validation Agent service (A2A, Phase 6B). Mechanical checks before a report is released:
counts add up, every finding has a location, lines are valid, evidence present, CWE ids well-formed.
TODO Phase 11: optional Foundry-hosted judge."""
import re
from collections import Counter

from common.agent_stub import make_agent_app, simulated_llm_usage
from common.metrics import REPORT_VALIDATION

CWE = re.compile(r'^CWE-\d+$')


def check(report: dict) -> list[str]:
    problems = []
    findings = report.get('findings')
    if findings is None or 'summary' not in report or not report.get('markdown'):
        return ['report is missing findings, summary or body']
    if dict(Counter(f['severity'] for f in findings)) != report['summary']:
        problems.append('severity counts do not match the findings')
    for f in findings:
        if not f.get('file_path') or f['start_line'] < 1 or f['end_line'] < f['start_line']:
            problems.append(f"{f.get('id')}: invalid location")
        if not f.get('evidence'):
            problems.append(f"{f.get('id')}: no evidence")
        if f.get('cwe') and not CWE.match(f['cwe']):
            problems.append(f"{f.get('id')}: malformed CWE {f['cwe']}")
    return problems


def handle(inp: dict) -> dict:
    report = inp.get('report_draft', {})
    problems = check(report)
    approved = not problems
    REPORT_VALIDATION.labels('approved' if approved else 'rejected').inc()
    simulated_llm_usage('report_validator', len(report.get('findings') or []), 300, 40)
    return {'report_status': 'approved' if approved else 'rejected', 'problems': problems}


app = make_agent_app('report-validator', 'Checks the report before it is released',
                     ['validate_report'], handle)
