"""Runs a scan through the LangGraph graph and records scan metrics."""
import time
import uuid

import graph
from common.logging import get_logger
from common.metrics import GATE_DECISIONS, SCAN_DURATION, SCANS, SCANS_IN_PROGRESS
from common.observability import current_trace_id, span

log = get_logger('orchestrator')
SCANS_DB: dict[str, dict] = {}  # TODO Phase 7: Cosmos DB
REPORTS: dict[str, dict] = {}   # TODO: Blob Storage


def new_scan(repo: str, ref: str | None, mode: str) -> str:
    scan_id = uuid.uuid4().hex[:12]
    SCANS_DB[scan_id] = {'scan_id': scan_id, 'repo': repo, 'ref': ref, 'mode': mode, 'status': 'queued'}
    return scan_id


def run_scan(scan_id: str) -> dict:
    rec = SCANS_DB[scan_id]
    with span('scan', scan_id=scan_id, repo=rec['repo'], mode=rec['mode']) as sp:
        rec['trace_id'] = current_trace_id()
        _run(scan_id, rec)
        if sp is not None:
            sp.set_attribute('codeguardian.decision', str(rec.get('decision')))
            sp.set_attribute('codeguardian.status', rec['status'])
    return rec


def _run(scan_id: str, rec: dict) -> None:
    rec['status'] = 'running'
    SCANS_IN_PROGRESS.inc()
    start = time.perf_counter()
    outcome = 'success'
    log.info('scan_id=%s started repo=%s mode=%s', scan_id, rec['repo'], rec['mode'])
    try:
        state = graph.app.invoke(
            {'scan_id': scan_id, 'repo': rec['repo'], 'ref': rec['ref'], 'mode': rec['mode']},
            config={'configurable': {'thread_id': scan_id}})
        report = state.get('report_draft', {})
        if state.get('report_status') != 'approved':
            outcome = 'failed'
        rec.update(status='completed' if outcome == 'success' else 'failed',
                   decision=state.get('decision'),
                   risk=report.get('risk'), summary=report.get('summary'),
                   files_scanned=state.get('files_scanned'),
                   candidates=len(state.get('candidate_findings', [])),
                   findings=len(state.get('validated_findings', [])),
                   rejected=len(state.get('rejected_findings', [])),
                   suppressed=len(state.get('suppressed_findings', [])),
                   report_attempts=state.get('retry_count', 0) + 1,
                   report_problems=state.get('report_problems', []),
                   validated_findings=state.get('validated_findings', []))
        REPORTS[scan_id] = report
    except Exception as e:
        outcome = 'failed'
        log.exception('scan_id=%s failed', scan_id)
        rec.update(status='failed', error=str(e))
        if rec['mode'] == 'pr':
            GATE_DECISIONS.labels('BLOCK').inc()  # fail closed
            rec['decision'] = 'BLOCK'
    finally:
        rec['duration_seconds'] = round(time.perf_counter() - start, 2)
        log.info('scan_id=%s finished outcome=%s decision=%s', scan_id, outcome, rec.get('decision'))
        SCANS_IN_PROGRESS.dec()
        SCANS.labels(rec['mode'], outcome).inc()
        SCAN_DURATION.labels(rec['mode']).observe(time.perf_counter() - start)
