"""Observability (Phase 13): OpenTelemetry traces to Application Insights when
APPLICATIONINSIGHTS_CONNECTION_STRING is set, plus structured log lines with the scan_id everywhere."""
from __future__ import annotations

import contextlib
import logging
import os
import time

log = logging.getLogger('codeguardian')
_TRACER = None
_READY = False


def setup(service: str = 'codeguardian') -> None:
    global _TRACER, _READY
    if _READY:
        return
    _READY = True
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
    if os.environ.get('APPLICATIONINSIGHTS_CONNECTION_STRING'):
        try:
            os.environ.setdefault('OTEL_SERVICE_NAME', service)
            from azure.monitor.opentelemetry import configure_azure_monitor
            configure_azure_monitor()
        except Exception as exc:                                 # telemetry must never break a scan
            log.warning('Application Insights not configured: %s', exc)
    try:
        from opentelemetry import trace
        _TRACER = trace.get_tracer('codeguardian')
    except Exception:
        _TRACER = None


@contextlib.contextmanager
def span(name: str, scan_id: str = '', **attrs):
    setup()
    t0 = time.monotonic()
    ctx = _TRACER.start_as_current_span(name) if _TRACER else contextlib.nullcontext()
    with ctx as sp:
        if sp is not None and hasattr(sp, 'set_attribute'):
            sp.set_attribute('codeguardian.scan_id', scan_id)
            for k, v in attrs.items():
                if isinstance(v, (str, int, float, bool)):
                    sp.set_attribute(f'codeguardian.{k}', v)
        try:
            yield sp
        finally:
            log.info('step=%s scan_id=%s seconds=%.2f %s', name, scan_id, time.monotonic() - t0,
                     ' '.join(f'{k}={v}' for k, v in attrs.items()))
