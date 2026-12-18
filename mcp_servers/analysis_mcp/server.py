# analysis_mcp/server.py (Phase 3)
# Runs deterministic tools and normalises output into the Finding schema (no LLM).
import json
import os
import subprocess
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

try:                                   # metrics are optional so tests/evaluate.py run without them
    from common.metrics import start_metrics_server, track_tool
except ImportError:                    # pragma: no cover
    def track_tool(server):
        return lambda fn: fn

    def start_metrics_server(port=None):
        pass

mcp = FastMCP('analysis-mcp', host='0.0.0.0', port=int(os.environ.get('PORT', 8000)),
                stateless_http=True, json_response=True)  # no idle SSE stream per client
ROOT = Path(os.environ.get('WORK_DIR', '/work')).resolve()

# Bandit severity -> CodeGuardian severity (Section 4.3)
SEVERITY = {'HIGH': 'critical', 'MEDIUM': 'major', 'LOW': 'minor'}
# Section 4.3 lists these as Critical whatever Bandit says:
# hard-coded secrets, SQL injection, command injection / RCE, unsafe deserialisation
CRITICAL_RULES = {'B105', 'B106', 'B107', 'B608', 'B602', 'B605', 'B307', 'B301', 'B506'}


def _safe(path: str) -> Path:
    p = (ROOT / path).resolve()
    if ROOT not in p.parents and p != ROOT:
        raise ValueError('Path outside workspace')
    return p


def normalise_bandit(raw: dict, base: Path) -> list[dict]:
    findings = []
    for i, r in enumerate(raw.get('results', []), 1):
        cwe = r.get('issue_cwe', {}).get('id')
        lines = r.get('line_range') or [r['line_number']]
        src = Path(r['filename']).read_text(errors='ignore').splitlines()
        evidence = '\n'.join(src[min(lines) - 1:max(lines)]).strip()
        severity = ('critical' if r['test_id'] in CRITICAL_RULES
                    else SEVERITY.get(r['issue_severity'], 'minor'))
        findings.append({
            'id': f'BAN-{i:04d}',
            'category': 'vulnerability',
            'severity': severity,
            'title': r['issue_text'],
            'file_path': str(Path(r['filename']).resolve().relative_to(base)),
            'start_line': min(lines),
            'end_line': max(lines),
            'evidence': evidence,
            'explanation': r['issue_text'],
            'rule_id': f"bandit:{r['test_id']}",
            'cwe': f'CWE-{cwe}' if cwe else None,
            'suggested_fix': 'See ' + r.get('more_info', 'Bandit documentation'),
        })
    return findings


@mcp.tool()
@track_tool('analysis-mcp')
def run_bandit(repo: str) -> list[dict]:
    """Run Bandit on a cloned repo and return normalised Finding JSON."""
    base = _safe(repo)
    proc = subprocess.run([sys.executable, '-m', 'bandit', '-r', str(base), '-f', 'json', '-q'],
                          capture_output=True, text=True, timeout=300)
    return normalise_bandit(json.loads(proc.stdout or '{}'), base)

# TODO: run_semgrep, run_dependency_audit, run_secret_scan, run_linter

if __name__ == '__main__':
    start_metrics_server()  # Prometheus metrics on :9100/metrics (METRICS_PORT)
    try:
        from common.observability import serve_mcp
        serve_mcp(mcp, 'analysis-mcp')          # JSON logs -> Logstash, traces -> Jaeger
    except ImportError:
        mcp.run(transport='streamable-http')
