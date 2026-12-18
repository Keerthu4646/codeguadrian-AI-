"""Shared FastAPI shell for the agent services (Phase 9 stand-in for the A2A SDK).

Gives every agent: GET /health, GET /.well-known/agent.json (agent card),
POST /a2a/tasks (the task endpoint the Orchestrator calls) and GET /metrics.
Each task is logged with its scan_id (X-Scan-Id header) so a scan can be traced.
"""
import os
import time
from typing import Callable

from fastapi import FastAPI, Header
from pydantic import BaseModel

from common.logging import get_logger
from common.metrics import instrument_app, record_llm_usage
from common.observability import setup_observability, span

# No LLM is wired in yet (Phases 5-6). When true, each agent records an estimated
# token count per task so the cost panels can be demonstrated. Set to false once the
# real Azure OpenAI calls report their own usage via record_llm_usage().
SIMULATE_LLM_USAGE = os.environ.get('SIMULATE_LLM_USAGE', 'true').lower() in ('1', 'true', 'yes')


def simulated_llm_usage(agent: str, items: int, prompt_per_item: int, completion_per_item: int) -> None:
    if SIMULATE_LLM_USAGE:
        record_llm_usage(agent, 1500 + items * prompt_per_item, 300 + items * completion_per_item)


class Task(BaseModel):
    input: dict


def make_agent_app(name: str, description: str, skills: list[str],
                   handler: Callable[[dict], dict]) -> FastAPI:
    app = FastAPI(title=f'CodeGuardian AI - {name}')
    setup_observability(name, app)          # JSON logs -> Logstash, traces -> Jaeger
    instrument_app(app, name)
    log = get_logger(name)
    card = {'name': name, 'description': description, 'skills': skills, 'version': '0.2.0',
            'endpoint': '/a2a/tasks', 'capabilities': {'streaming': False}}

    @app.get('/health')
    def health():
        return {'status': 'ok', 'service': name}

    @app.get('/.well-known/agent.json')
    def agent_card():
        return card

    @app.post('/a2a/tasks')
    def run_task(task: Task, x_scan_id: str = Header(default='-')):
        start = time.perf_counter()
        log.info('scan_id=%s task received by %s', x_scan_id, name)
        with span(f'{name}.task', scan_id=x_scan_id, agent=name):
            out = handler(task.input)
        log.info('scan_id=%s task completed by %s in %.0fms', x_scan_id, name,
                 (time.perf_counter() - start) * 1000)
        return {'output': out}

    return app


def call_mcp_tool(url: str, tool: str, args: dict):
    """Call an MCP tool over streamable HTTP and return its result (sync wrapper)."""
    import asyncio
    import json
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async def _run():
        async with streamablehttp_client(url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool, args)
                if result.isError:
                    raise RuntimeError(result.content[0].text)
                if result.structuredContent is not None:
                    data = result.structuredContent
                    return data.get('result', data) if isinstance(data, dict) else data
                texts = [c.text for c in result.content]
                try:
                    return [json.loads(t) for t in texts]
                except json.JSONDecodeError:
                    return '\n'.join(texts)
    return asyncio.run(_run())
