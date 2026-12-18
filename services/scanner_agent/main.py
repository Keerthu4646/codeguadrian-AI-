"""Scanner Agent service (A2A). Collects evidence through MCP tools:
repo-mcp lists the files, analysis-mcp runs Bandit and returns normalised findings.
TODO Phase 5: add the LLM review in agent.py on the riskiest files."""
import os

from common.agent_stub import call_mcp_tool, make_agent_app, simulated_llm_usage
from common.logging import get_logger

log = get_logger('scanner-agent')
ANALYSIS_MCP = os.environ.get('ANALYSIS_MCP_URL', 'http://analysis-mcp:8000/mcp')
REPO_MCP = os.environ.get('REPO_MCP_URL', 'http://repo-mcp:8000/mcp')


def handle(inp: dict) -> dict:
    repo = inp['repo']
    try:
        files = call_mcp_tool(REPO_MCP, 'list_files', {'repo': repo})
    except Exception as e:                      # file list is informational only
        log.warning('repo-mcp list_files failed: %s', e)
        files = []
    findings = call_mcp_tool(ANALYSIS_MCP, 'run_bandit', {'repo': repo})   # errors -> scan fails closed
    simulated_llm_usage('scanner', len(files), 900, 120)
    return {'candidate_findings': findings, 'files_scanned': len(files), 'tools': ['bandit']}


app = make_agent_app('scanner-agent', 'Finds vulnerabilities, bugs and smells with evidence',
                     ['scan_files', 'scan_diff'], handle)
