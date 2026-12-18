"""Prometheus metrics shared by every CodeGuardian service (Phase 13 observability).

Two groups of metrics live here:

1. HTTP metrics (fastapi_*). Their names and labels match the community Grafana
   dashboard "FastAPI Observability" (grafana.com ID 16110), so that dashboard
   works unchanged. Pick a service in its `app_name` dropdown.

2. CodeGuardian business metrics (codeguardian_*): scans, gate decisions,
   findings, validator verdicts, LLM tokens and cost, MCP tool calls and A2A calls.
   They feed the "CodeGuardian AI - Scan & PR Gate KPIs" dashboard.

Usage in a FastAPI service:
    from common.metrics import instrument_app
    app = FastAPI(); instrument_app(app, 'scanner-agent')

Usage in a non-HTTP process (e.g. an MCP server):
    from common.metrics import start_metrics_server; start_metrics_server()
"""
from __future__ import annotations

import functools
import os
import time
from typing import Callable, Tuple

from prometheus_client import (CONTENT_TYPE_LATEST, Counter, Gauge, Histogram,
                               generate_latest, start_http_server)

# ---------------------------------------------------------------------------
# 1. HTTP metrics: names/labels required by Grafana dashboard 16110
# ---------------------------------------------------------------------------
APP_INFO = Gauge('fastapi_app_info', 'FastAPI application information.', ['app_name'])
REQUESTS = Counter('fastapi_requests_total', 'Total count of requests by method and path.',
                   ['method', 'path', 'app_name'])
RESPONSES = Counter('fastapi_responses_total',
                    'Total count of responses by method, path and status codes.',
                    ['method', 'path', 'status_code', 'app_name'])
REQUEST_TIME = Histogram('fastapi_requests_duration_seconds',
                         'Histogram of requests processing time by path (in seconds)',
                         ['method', 'path', 'app_name'])
EXCEPTIONS = Counter('fastapi_exceptions_total',
                     'Total count of exceptions raised by path and exception type',
                     ['method', 'path', 'exception_type', 'app_name'])
IN_PROGRESS = Gauge('fastapi_requests_in_progress',
                    'Gauge of requests by method and path currently being processed',
                    ['method', 'path', 'app_name'])

# ---------------------------------------------------------------------------
# 2. CodeGuardian business metrics (Phase 13 list: scan duration, tokens,
#    tool calls, findings by severity, gate decisions)
# ---------------------------------------------------------------------------
SCAN_BUCKETS = (5, 10, 20, 30, 60, 90, 120, 180, 300, 450, 600, 900)

SCANS = Counter('codeguardian_scans_total', 'Completed scans by mode and outcome.',
                ['mode', 'outcome'])                    # outcome: success | failed
SCAN_DURATION = Histogram('codeguardian_scan_duration_seconds',
                          'End-to-end scan duration (PR mode = PR gate latency).',
                          ['mode'], buckets=SCAN_BUCKETS)
SCANS_IN_PROGRESS = Gauge('codeguardian_scans_in_progress', 'Scans currently running.')
GATE_DECISIONS = Counter('codeguardian_gate_decisions_total', 'PR gate decisions.',
                         ['decision'])  # APPROVE | APPROVE_WITH_WARNINGS | BLOCK
FINDINGS = Counter('codeguardian_findings_total', 'Validated findings in reports.',
                   ['severity', 'category'])
VALIDATOR_VERDICTS = Counter('codeguardian_validator_verdicts_total',
                             'Code Validation Agent verdicts on candidate findings.',
                             ['verdict'])               # accepted | rejected
SUPPRESSED = Counter('codeguardian_findings_suppressed_total',
                     'Findings hidden by long-term memory (accepted false positives).',
                     ['severity', 'category'])
REPORT_VALIDATION = Counter('codeguardian_report_validation_total',
                            'Report Validator results.', ['result'])  # approved | rejected
LLM_TOKENS = Counter('codeguardian_llm_tokens_total', 'LLM tokens used.',
                     ['agent', 'type'])                 # type: prompt | completion
LLM_COST = Counter('codeguardian_llm_cost_usd_total',
                   'Estimated LLM cost in USD (prices from env).', ['agent'])
TOOL_CALLS = Counter('codeguardian_tool_calls_total', 'MCP tool calls.',
                     ['server', 'tool', 'status'])      # status: ok | error
TOOL_DURATION = Histogram('codeguardian_tool_call_duration_seconds',
                          'MCP tool call duration.', ['server', 'tool'])
A2A_CALLS = Counter('codeguardian_a2a_calls_total', 'Orchestrator -> agent A2A calls.',
                    ['target', 'status'])
A2A_DURATION = Histogram('codeguardian_a2a_call_duration_seconds',
                         'Orchestrator -> agent A2A call duration.', ['target'],
                         buckets=(.05, .1, .25, .5, 1, 2.5, 5, 10, 30, 60, 120))
WEBHOOK_EVENTS = Counter('codeguardian_webhook_events_total', 'GitHub webhook events.',
                         ['event', 'result'])           # result: accepted | ignored | rejected

# Placeholder prices: set these to your Azure OpenAI deployment's real prices.
PRICE_PROMPT_PER_1K = float(os.environ.get('LLM_PRICE_PROMPT_PER_1K', '0.0025'))
PRICE_COMPLETION_PER_1K = float(os.environ.get('LLM_PRICE_COMPLETION_PER_1K', '0.01'))


def record_llm_usage(agent: str, prompt_tokens: int, completion_tokens: int) -> None:
    """Call after every LLM call, e.g. with response.usage_metadata from LangChain."""
    LLM_TOKENS.labels(agent, 'prompt').inc(prompt_tokens)
    LLM_TOKENS.labels(agent, 'completion').inc(completion_tokens)
    LLM_COST.labels(agent).inc(prompt_tokens / 1000 * PRICE_PROMPT_PER_1K
                               + completion_tokens / 1000 * PRICE_COMPLETION_PER_1K)


def track_tool(server: str) -> Callable:
    """Decorator for MCP tools: counts calls/errors and times them."""
    def wrap(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            from common.observability import span
            start = time.perf_counter()
            status = 'ok'
            try:
                with span(f'tool.{fn.__name__}', server=server, tool=fn.__name__):
                    return fn(*args, **kwargs)
            except Exception:
                status = 'error'
                raise
            finally:
                import logging
                logging.getLogger(server).info('tool=%s status=%s %.0fms', fn.__name__, status,
                                               (time.perf_counter() - start) * 1000)
                TOOL_CALLS.labels(server, fn.__name__, status).inc()
                TOOL_DURATION.labels(server, fn.__name__).observe(time.perf_counter() - start)
        return inner
    return wrap


# ---------------------------------------------------------------------------
# FastAPI wiring
# ---------------------------------------------------------------------------
def instrument_app(app, app_name: str) -> None:
    """Add the HTTP metrics middleware and a GET /metrics endpoint to a FastAPI app."""
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import Response
    from starlette.routing import Match

    def get_path(request) -> Tuple[str, bool]:
        for route in request.app.routes:
            match, _ = route.matches(request.scope)
            if match == Match.FULL:
                # included routers (FastAPI >= 0.120) have no .path; fall back to the URL
                return getattr(route, 'path', None) or request.url.path, True
        return request.url.path, False

    class PrometheusMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            method = request.method
            path, handled = get_path(request)
            if not handled:
                return await call_next(request)
            IN_PROGRESS.labels(method, path, app_name).inc()
            REQUESTS.labels(method, path, app_name).inc()
            start = time.perf_counter()
            status_code = 500
            try:
                response = await call_next(request)
                status_code = response.status_code
                REQUEST_TIME.labels(method, path, app_name).observe(time.perf_counter() - start)
                return response
            except BaseException as e:
                EXCEPTIONS.labels(method, path, type(e).__name__, app_name).inc()
                raise
            finally:
                RESPONSES.labels(method, path, str(status_code), app_name).inc()
                IN_PROGRESS.labels(method, path, app_name).dec()

    APP_INFO.labels(app_name).set(1)
    app.add_middleware(PrometheusMiddleware)

    @app.get('/metrics', include_in_schema=False)
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def start_metrics_server(port: int | None = None) -> None:
    """Expose /metrics on a side port for processes that are not FastAPI apps."""
    start_http_server(port or int(os.environ.get('METRICS_PORT', '9100')))
