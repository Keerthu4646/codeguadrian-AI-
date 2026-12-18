"""Code Validation Agent service (A2A, Phase 6A + Phase 7 memory).

For every candidate finding:
 1. Evidence check: re-reads the stated lines through repo-mcp; the evidence must really be there.
 2. Advisory-rule filter: drops tool warnings that are not exploitable on their own
    (e.g. "subprocess module imported"), configurable with VALIDATOR_ADVISORY_RULES.
 3. Memory: findings matching an accepted false positive (same repo, rule title, file pattern)
    are suppressed but returned in 'suppressed_findings' for the report appendix.
A critical finding proven by a tool is never dropped by rule 2.
"""
import fnmatch
import os

from common.agent_stub import call_mcp_tool, make_agent_app, simulated_llm_usage
from common.logging import get_logger
from common.metrics import SUPPRESSED, VALIDATOR_VERDICTS

log = get_logger('validator-agent')
REPO_MCP = os.environ.get('REPO_MCP_URL', 'http://repo-mcp:8000/mcp')
ADVISORY = {r.strip() for r in os.environ.get(
    'VALIDATOR_ADVISORY_RULES', 'bandit:B403,bandit:B404,bandit:B603,bandit:B607').split(',') if r.strip()}


def _norm(text: str) -> str:
    return ''.join(text.split())


def evidence_ok(repo: str, f: dict) -> bool:
    """True when the finding's evidence appears at the stated lines in the real file."""
    try:
        text = call_mcp_tool(REPO_MCP, 'read_file', {'repo': repo, 'path': f['file_path'],
                                                     'start': f['start_line'], 'end': f['end_line']})
    except Exception as e:
        log.warning('evidence check failed for %s: %s', f.get('id'), e)
        return False
    code = '\n'.join(line.split(': ', 1)[-1] for line in str(text).splitlines())
    return bool(f.get('evidence')) and _norm(f['evidence']) in _norm(code)


def matching_suppression(f: dict, suppressions: list[dict]) -> dict | None:
    for s in suppressions:
        if s['title'] == f['title'] and fnmatch.fnmatch(f['file_path'], s['file_pattern']):
            return s
    return None


def handle(inp: dict) -> dict:
    repo = inp['repo']
    validated, suppressed, rejected = [], [], []
    for f in inp.get('candidate_findings', []):
        reason = None
        if not evidence_ok(repo, f):
            reason = 'evidence not found at stated lines'
        elif f.get('rule_id') in ADVISORY and f['severity'] != 'critical':
            reason = 'advisory rule, not exploitable on its own'
        if reason:
            VALIDATOR_VERDICTS.labels('rejected').inc()
            rejected.append({'id': f['id'], 'rule_id': f.get('rule_id'), 'file_path': f['file_path'],
                             'start_line': f['start_line'], 'reason': reason})
            continue
        VALIDATOR_VERDICTS.labels('accepted').inc()
        f = {**f, 'validated': True, 'confidence': 1.0}   # tool-proven + evidence confirmed
        rule = matching_suppression(f, inp.get('suppressions', []))
        if rule:
            SUPPRESSED.labels(f['severity'], f['category']).inc()
            suppressed.append({**f, 'suppressed_by': rule['decided_by'],
                               'suppression_reason': rule['reason'], 'suppressed_at': rule['created_at']})
        else:
            validated.append(f)
    simulated_llm_usage('validator', len(inp.get('candidate_findings', [])), 700, 90)
    return {'validated_findings': validated, 'suppressed_findings': suppressed,
            'rejected_findings': rejected}


app = make_agent_app('validator-agent', 'Validates findings against the code and applies memory',
                     ['validate_findings'], handle)
