"""Report Generator Agent service: builds the report (capstone section 7 layout)."""
from collections import Counter
from datetime import datetime, timezone

from common.agent_stub import make_agent_app, simulated_llm_usage

SEV_ORDER = ['critical', 'major', 'minor', 'info']


def risk(by_sev: Counter) -> str:
    if by_sev['critical']: return 'HIGH'
    if by_sev['major']: return 'MEDIUM'
    if by_sev['minor']: return 'LOW'
    return 'NONE'


def to_markdown(r: dict) -> str:
    lines = [f"# CodeGuardian AI report: {r['repo']}", '',
             '## 1. Executive summary', '',
             f"- Repository: {r['repo']}  |  Ref: {r.get('ref') or 'default branch'}  |  Mode: {r['mode']}",
             f"- Scan date: {r['generated_at']}",
             f"- Overall risk: **{r['risk']}**",
             '- Findings by severity: ' + ', '.join(f"{k} {r['summary'].get(k, 0)}" for k in SEV_ORDER),
             f"- Suppressed by memory: {len(r['suppressed'])}  |  Rejected by validator: {len(r['rejected'])}",
             f"- Tools: {', '.join(r.get('tools') or ['bandit'])}", '',
             '## 2. Findings', '']
    if not r['findings']:
        lines.append('No validated findings.')
    for i, f in enumerate(r['findings'], 1):
        lines += [f"### {i}. [{f['severity'].upper()}] {f['title']}",
                  f"- Location: `{f['file_path']}` lines {f['start_line']}-{f['end_line']}",
                  f"- Category: {f['category']}  |  CWE: {f.get('cwe') or '-'}  |  OWASP: {f.get('owasp') or '-'}  |  Confidence: {f.get('confidence')}",
                  f"- Rule: {f.get('rule_id') or '-'}  |  Evidence: `{f['evidence'].splitlines()[0] if f['evidence'] else ''}`",
                  f"- Why: {f['explanation']}",
                  f"- Fix: {f['suggested_fix']}", '']
    lines += ['', '## 4. Rejected by the Code Validation Agent', '']
    if not r['rejected']:
        lines.append('None.')
    for f in r['rejected']:
        lines.append(f"- {f['rule_id']} in `{f['file_path']}` line {f['start_line']}: {f['reason']}")
    lines += ['', '## 5. Suppressed findings (long-term memory)', '']
    if not r['suppressed']:
        lines.append('None.')
    for f in r['suppressed']:
        lines.append(f"- [{f['severity'].upper()}] {f['title']} in `{f['file_path']}`: "
                     f"suppressed by {f['suppressed_by']} on {f['suppressed_at']} ({f['suppression_reason']})")
    return '\n'.join(lines) + '\n'


def handle(inp: dict) -> dict:
    findings = sorted(inp.get('validated_findings', []), key=lambda f: SEV_ORDER.index(f['severity']))
    by_sev = Counter(f['severity'] for f in findings)
    report = {'repo': inp.get('repo'), 'ref': inp.get('ref'), 'mode': inp.get('mode'),
              'generated_at': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC'),
              'risk': risk(by_sev), 'summary': dict(by_sev), 'findings': findings,
              'suppressed': inp.get('suppressed_findings', []),
              'rejected': inp.get('rejected_findings', []), 'tools': inp.get('tools')}
    report['markdown'] = to_markdown(report)
    simulated_llm_usage('report', len(findings), 400, 250)
    return {'report_draft': report}


app = make_agent_app('report-agent', 'Builds the scan report (section 7 layout)', ['build_report'], handle)
