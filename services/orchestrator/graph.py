# orchestrator/graph.py (Phase 8 graph; every step is an A2A call to an agent service - Phase 9)
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver  # replace with a durable store

import memory
from common.a2a import call_agent
import time

from common.logging import get_logger
from common.metrics import FINDINGS, GATE_DECISIONS
from common.observability import span

log = get_logger('orchestrator.graph')


def step(name, fn):
    """Wraps a LangGraph node: one trace span and a start/finish log line per workflow step."""
    def run(s):
        sid = s.get('scan_id')
        log.info('scan_id=%s step=%s started', sid, name)
        start = time.perf_counter()
        with span(f'step.{name}', scan_id=sid, step=name):
            try:
                out = fn(s)
            except Exception:
                log.error('scan_id=%s step=%s failed', sid, name, exc_info=True)
                raise
        log.info('scan_id=%s step=%s finished in %.0fms', sid, name, (time.perf_counter() - start) * 1000)
        return out
    return run


class ScanState(TypedDict, total=False):
    scan_id: str; repo: str; ref: str; mode: str
    candidate_findings: list; validated_findings: list
    suppressed_findings: list; rejected_findings: list; tools: list; files_scanned: int
    report_draft: dict; report_status: str; report_problems: list; retry_count: int; decision: str


def prepare_repo(s): return {}  # TODO: repo-mcp clone_repo (the demo repos are mounted at /work)


def scan(s):
    out = call_agent('scanner', 'SCANNER_A2A_URL', {'repo': s['repo'], 'ref': s.get('ref')}, s['scan_id'])
    return {'candidate_findings': out['candidate_findings'], 'tools': out.get('tools', []),
            'files_scanned': out.get('files_scanned', 0)}


def validate_findings(s):
    out = call_agent('validator', 'VALIDATOR_A2A_URL',
                     {'repo': s['repo'], 'candidate_findings': s.get('candidate_findings', []),
                      'suppressions': memory.list_suppressions(s['repo'])}, s['scan_id'])
    return {'validated_findings': out['validated_findings'],
            'suppressed_findings': out.get('suppressed_findings', []),
            'rejected_findings': out.get('rejected_findings', [])}


def build_report(s):
    out = call_agent('report', 'REPORT_A2A_URL',
                     {'repo': s['repo'], 'ref': s.get('ref'), 'mode': s['mode'], 'tools': s.get('tools'),
                      'validated_findings': s.get('validated_findings', []),
                      'suppressed_findings': s.get('suppressed_findings', []),
                      'rejected_findings': s.get('rejected_findings', [])}, s['scan_id'])
    return {'report_draft': out['report_draft'], 'retry_count': s.get('retry_count', -1) + 1}


def validate_report(s):
    out = call_agent('report_validator', 'REPORT_VALIDATOR_A2A_URL',
                     {'report_draft': s.get('report_draft', {})}, s['scan_id'])
    return {'report_status': out['report_status'], 'report_problems': out.get('problems', [])}


def decide_pr(s):
    out = call_agent('pr_gate', 'PRGATE_A2A_URL',
                     {'validated_findings': s.get('validated_findings', [])}, s['scan_id'])
    GATE_DECISIONS.labels(out['decision']).inc()
    return {'decision': out['decision']}


def publish(s):
    for f in s.get('validated_findings', []):
        FINDINGS.labels(f['severity'], f['category']).inc()
    return {}  # TODO: Blob report + github-mcp check run


def fail(s):
    if s.get('mode') == 'pr':
        GATE_DECISIONS.labels('BLOCK').inc()  # fail closed
    return {'decision': 'BLOCK'}


def route_after_report_check(s: ScanState) -> str:
    if s['report_status'] == 'approved':
        return 'decide_pr' if s['mode'] == 'pr' else 'publish'
    return 'build_report' if s.get('retry_count', 0) < 1 else 'fail'   # rebuild once, then block


g = StateGraph(ScanState)
for name, fn in [('prepare_repo', prepare_repo), ('scan', scan),
                 ('validate_findings', validate_findings),
                 ('build_report', build_report), ('validate_report', validate_report),
                 ('decide_pr', decide_pr), ('publish', publish), ('fail', fail)]:
    g.add_node(name, step(name, fn))
g.add_edge(START, 'prepare_repo')
g.add_edge('prepare_repo', 'scan')
g.add_edge('scan', 'validate_findings')
g.add_edge('validate_findings', 'build_report')
g.add_edge('build_report', 'validate_report')
g.add_conditional_edges('validate_report', route_after_report_check,
    {'decide_pr': 'decide_pr', 'publish': 'publish',
     'build_report': 'build_report', 'fail': 'fail'})
g.add_edge('decide_pr', 'publish'); g.add_edge('publish', END); g.add_edge('fail', END)
checkpointer = MemorySaver()
app = g.compile(checkpointer=checkpointer)
