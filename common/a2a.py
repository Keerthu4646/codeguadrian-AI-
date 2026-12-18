"""Minimal A2A-style client used by the Orchestrator (Phase 9 stand-in).

Each agent exposes POST /a2a/tasks {"input": {...}} -> {"output": {...}}.
Every call carries the scan_id as a correlation id (X-Scan-Id header), so one
scan can be traced across all services (Phase 9 checkpoint). Swap this for the
A2A Python SDK client later; keep the metrics and trace calls.
"""
import os
import time
from collections import defaultdict
from datetime import datetime, timezone

import httpx

from common.logging import get_logger
from common.metrics import A2A_CALLS, A2A_DURATION

TIMEOUT = float(os.environ.get('A2A_TIMEOUT_SECONDS', '120'))
TRACES: dict[str, list[dict]] = defaultdict(list)   # scan_id -> hops
log = get_logger('a2a')


def call_agent(target: str, url_env: str, payload: dict, scan_id: str = '-') -> dict:
    base = os.environ.get(url_env)
    if not base:
        raise RuntimeError(f'{url_env} is not set')
    start = time.perf_counter()
    status = 'ok'
    try:
        r = httpx.post(f"{base.rstrip('/')}/a2a/tasks", json={'input': payload},
                       headers={'X-Scan-Id': scan_id}, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()['output']
    except Exception:
        status = 'error'
        raise
    finally:
        ms = round((time.perf_counter() - start) * 1000, 1)
        A2A_CALLS.labels(target, status).inc()
        A2A_DURATION.labels(target).observe(ms / 1000)
        TRACES[scan_id].append({'hop': len(TRACES[scan_id]) + 1, 'from': 'orchestrator',
                                'to': target, 'status': status, 'duration_ms': ms,
                                'at': datetime.now(timezone.utc).isoformat(timespec='seconds')})
        log.info('scan_id=%s a2a orchestrator -> %s status=%s %sms', scan_id, target, status, ms)
