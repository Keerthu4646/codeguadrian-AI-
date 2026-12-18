"""PR Gate Agent skills (A2A: decide_pr, publish_result). The decision is code, not the LLM (section 4.4)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'mcp_servers' / 'github_mcp'))

SEV = ['critical', 'major', 'minor', 'info']


def decide_pr(findings: list, errors: list | None = None, report_failed: bool = False) -> dict:
    if errors or report_failed:
        return {'decision': 'block', 'reason': 'scan or report validation failed (fail closed)'}
    # Section 4.4: only critical/major vulnerabilities, bugs or errors block - code smells never do
    blocking = [f for f in findings if f['severity'] in ('critical', 'major') and f.get('category') != 'code_smell']
    if blocking:
        return {'decision': 'block', 'reason': f'{len(blocking)} critical/major findings'}
    if findings:
        return {'decision': 'approve_with_warnings', 'reason': f'{len(findings)} minor/info findings'}
    return {'decision': 'approve', 'reason': 'no findings'}


def summary_markdown(decision: str, reason: str, findings: list, report_url: str = '') -> str:
    counts = {s: sum(1 for f in findings if f['severity'] == s) for s in SEV}
    lines = [f'### CodeGuardian AI: **{decision.upper().replace("_", " ")}**', '', reason, '',
             '| critical | major | minor | info |', '|---|---|---|---|',
             f"| {counts['critical']} | {counts['major']} | {counts['minor']} | {counts['info']} |", '']
    for f in [f for f in findings if f['severity'] in ('critical', 'major') and f.get('category') != 'code_smell'][:10]:
        lines.append(f"- **{f['severity']}** `{f['file_path']}:{f['start_line']}` {f['title']}")
    if report_url:
        lines += ['', f'Full report: {report_url}']
    return '\n'.join(lines)


def publish_result(pr: dict, decision: str, reason: str, findings: list, report_url: str = '') -> dict:
    """Post the gate result to GitHub: check run / commit status, line annotations and a review."""
    import github_client as gh
    passed = decision in ('approve', 'approve_with_warnings', 'approve_override')
    summary = summary_markdown(decision, reason, findings, report_url)
    annotations = [{'path': f['file_path'], 'start_line': f['start_line'], 'end_line': f['end_line'],
                    'annotation_level': 'failure' if f['severity'] in ('critical', 'major') else 'warning',
                    'title': f"{f['severity']}: {f['title']}"[:255],
                    'message': (f.get('explanation') or f['title'])[:1000]} for f in findings]
    handle = pr.get('check') or {'kind': 'status', 'sha': pr['head_sha']}
    gh.publish_result(pr['repo'], handle, passed, f'{decision.replace("_", " ")}: {reason}'[:140], summary,
                      annotations, report_url)
    event = 'APPROVE' if passed else 'REQUEST_CHANGES'
    review = gh.submit_review(pr['repo'], pr['number'], event, summary)
    return {'posted': True, 'event': event, 'review_fallback': review.get('fallback')}


def start_check(pr: dict) -> dict:
    import github_client as gh
    return gh.start_check(pr['repo'], pr['head_sha'])


SKILLS = {'decide_pr': decide_pr, 'publish_result': publish_result, 'start_check': start_check}
