"""Logs and traces for every CodeGuardian service (Phase 13 observability).

Call once at start-up:   setup_observability('scanner-agent', app)

LOGS   - every log record becomes one JSON line sent over TCP to Logstash (LOGSTASH_HOST:LOGSTASH_PORT),
         which stores it in Elasticsearch; Kibana shows it. Fields: @timestamp, level, service, logger,
         message, scan_id, step, trace_id, span_id, exception. Console logging is unchanged.
TRACES - OpenTelemetry: incoming HTTP requests (FastAPI / MCP), outgoing HTTP calls (httpx: A2A and MCP
         clients) and the LangGraph steps become spans of one trace per scan, exported over OTLP/HTTP to
         OTEL_EXPORTER_OTLP_ENDPOINT (Jaeger). The W3C 'traceparent' header links the services.

Both are optional: without the env variables (or without the packages) the service runs as before.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import socket
import threading
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone

SERVICE = os.environ.get('SERVICE_NAME', 'codeguardian')
_SCAN_ID = re.compile(r'scan_id=([0-9a-zA-Z_-]+)')
_STEP = re.compile(r'step=([0-9a-zA-Z_-]+)')
_configured = False

try:
    from opentelemetry import trace as _otel_trace
except ImportError:                                  # tracing packages not installed
    _otel_trace = None


# --------------------------------------------------------------------------- logs
class LogstashHandler(logging.Handler):
    """Non-blocking: records go to a queue; a background thread sends JSON lines over TCP.
    If Logstash is down, records are dropped (never blocks or crashes the service)."""

    def __init__(self, host: str, port: int, service: str):
        super().__init__()
        self.addr, self.service = (host, port), service
        self.q: queue.Queue[str] = queue.Queue(maxsize=10000)
        threading.Thread(target=self._sender, daemon=True, name='logstash-sender').start()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.q.put_nowait(json.dumps(self.to_dict(record), default=str) + '\n')
        except queue.Full:
            pass

    def to_dict(self, record: logging.LogRecord) -> dict:
        msg = record.getMessage()
        doc = {'@timestamp': datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec='milliseconds'),
               'level': record.levelname, 'service': self.service, 'logger': record.name, 'message': msg}
        for key, rx in (('scan_id', _SCAN_ID), ('step', _STEP)):
            m = getattr(record, key, None) or (rx.search(msg).group(1) if rx.search(msg) else None)
            if m:
                doc[key] = m
        if _otel_trace is not None:
            ctx = _otel_trace.get_current_span().get_span_context()
            if ctx.is_valid:
                doc['trace_id'], doc['span_id'] = f'{ctx.trace_id:032x}', f'{ctx.span_id:016x}'
        if record.exc_info:
            doc['exception'] = ''.join(traceback.format_exception(*record.exc_info))
        return doc

    def _sender(self) -> None:
        sock = None
        while True:
            line = self.q.get()
            while True:
                try:
                    if sock is None:
                        sock = socket.create_connection(self.addr, timeout=3)
                    sock.sendall(line.encode())
                    break
                except OSError:
                    try:
                        sock and sock.close()
                    except OSError:
                        pass
                    sock = None
                    time.sleep(2)
                    if self.q.qsize() > 9000:       # Logstash down for long: drop this record
                        break


def _setup_logging(service: str) -> None:
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
    host = os.environ.get('LOGSTASH_HOST')
    if host:
        handler = LogstashHandler(host, int(os.environ.get('LOGSTASH_PORT', '5000')), service)
        handler.setLevel(logging.INFO)
        for name in ('', 'uvicorn.error'):           # app logs + server start/stop/errors
            logging.getLogger(name).addHandler(handler)
        for noisy in ('httpx', 'httpcore', 'mcp'):          # MCP library chatter (sessions, protocol)
            logging.getLogger(noisy).setLevel(logging.WARNING)


# --------------------------------------------------------------------------- traces
def _setup_tracing(service: str, app=None) -> None:
    if _otel_trace is None or not os.environ.get('OTEL_EXPORTER_OTLP_ENDPOINT'):
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({'service.name': service,
                                                        'service.namespace': 'codeguardian'}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    _otel_trace.set_tracer_provider(provider)
    try:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        HTTPXClientInstrumentor().instrument()       # A2A + MCP client calls carry the trace
    except ImportError:
        pass
    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        FastAPIInstrumentor.instrument_app(app, excluded_urls='health,metrics',
                                           exclude_spans=['receive', 'send'])   # keep traces readable


def setup_observability(service: str, app=None) -> None:
    """Configure JSON logs to Logstash and OpenTelemetry traces for this service (idempotent)."""
    global SERVICE, _configured
    if _configured:
        return
    _configured = True
    SERVICE = service
    _setup_logging(service)
    _setup_tracing(service, app)


@contextmanager
def span(name: str, **attributes):
    """Manual span, e.g. one per LangGraph step:  with span('graph.scan', scan_id=...): ..."""
    if _otel_trace is None:
        yield None
        return
    with _otel_trace.get_tracer('codeguardian').start_as_current_span(name) as s:
        for k, v in attributes.items():
            if v is not None:
                s.set_attribute(f'codeguardian.{k}', v if isinstance(v, (str, int, float, bool)) else str(v))
        yield s


def current_trace_id() -> str | None:
    if _otel_trace is None:
        return None
    ctx = _otel_trace.get_current_span().get_span_context()
    return f'{ctx.trace_id:032x}' if ctx.is_valid else None


def serve_mcp(mcp, service: str) -> None:
    """Run a FastMCP server with tracing (ASGI middleware) instead of mcp.run()."""
    import uvicorn
    setup_observability(service)
    app = mcp.streamable_http_app()
    if _otel_trace is not None and os.environ.get('OTEL_EXPORTER_OTLP_ENDPOINT'):
        from opentelemetry.instrumentation.asgi import OpenTelemetryMiddleware
        app = OpenTelemetryMiddleware(app, exclude_spans=['receive', 'send'])
    uvicorn.run(app, host=mcp.settings.host, port=mcp.settings.port, log_level='info')
