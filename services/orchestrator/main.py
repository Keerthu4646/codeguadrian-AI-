"""Orchestrator entry point.

Scans:   POST /scans (runs the scan and returns the result), GET /scans, GET /scans/{id},
         GET /scans/{id}/report (markdown), GET /scans/{id}/trace (A2A hops)
Memory:  GET/POST /memory/suppressions, DELETE /memory/suppressions/{id}
Other:   POST /webhooks/github, GET /health, GET /metrics
"""
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

import memory
from common.a2a import TRACES
from common.metrics import instrument_app
from common.observability import setup_observability
from scans import REPORTS, SCANS_DB, new_scan, run_scan
from webhook import api as webhook_api

app = FastAPI(title='CodeGuardian AI Orchestrator')
setup_observability('orchestrator', app)    # JSON logs -> Logstash, traces -> Jaeger
instrument_app(app, 'orchestrator')
app.include_router(webhook_api.router)


class ScanRequest(BaseModel):
    repo: str                                   # folder under evaluation/, e.g. seeded_repo
    ref: str = 'main'
    mode: Literal['full', 'repo', 'pr'] = 'full'


class SuppressionRequest(BaseModel):
    repo: str
    title: str                      # finding title, e.g. "Possible hardcoded password: 'not-a-real-secret'"
    file_pattern: str               # glob, e.g. "tests/fixtures/*"
    reason: str
    decided_by: str


def _scan(scan_id: str) -> dict:
    if scan_id not in SCANS_DB:
        raise HTTPException(404, 'scan not found')
    return SCANS_DB[scan_id]


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.post('/scans')
def start_scan(req: ScanRequest):
    mode = 'full' if req.mode == 'repo' else req.mode
    return run_scan(new_scan(req.repo, req.ref, mode))


@app.get('/scans')
def list_scans(limit: int = 20):
    rows = list(SCANS_DB.values())[-limit:]
    return [{k: r.get(k) for k in ('scan_id', 'repo', 'mode', 'status', 'decision', 'findings',
                                   'suppressed', 'duration_seconds')} for r in reversed(rows)]


@app.get('/scans/{scan_id}')
def get_scan(scan_id: str):
    return _scan(scan_id)


@app.get('/scans/{scan_id}/report', response_class=PlainTextResponse)
def get_report(scan_id: str):
    _scan(scan_id)
    if scan_id not in REPORTS:
        raise HTTPException(404, 'report not ready')
    return REPORTS[scan_id]['markdown']


@app.get('/scans/{scan_id}/trace')
def get_trace(scan_id: str):
    _scan(scan_id)
    return {'scan_id': scan_id, 'hops': TRACES.get(scan_id, [])}


@app.get('/memory/suppressions')
def list_suppressions(repo: str | None = None):
    return memory.list_suppressions(repo)


@app.post('/memory/suppressions', status_code=201)
def add_suppression(req: SuppressionRequest):
    return memory.add_suppression(**req.model_dump())


@app.delete('/memory/suppressions/{sid}')
def delete_suppression(sid: str):
    if not memory.delete_suppression(sid):
        raise HTTPException(404, 'suppression not found')
    return {'deleted': sid}
