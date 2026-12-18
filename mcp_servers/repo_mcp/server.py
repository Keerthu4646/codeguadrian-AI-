# repo_mcp/server.py (illustrative, Phase 3)
from pathlib import Path
from mcp.server.fastmcp import FastMCP

try:                                   # metrics are optional so tests/evaluate.py run without them
    from common.metrics import start_metrics_server, track_tool
except ImportError:                    # pragma: no cover
    def track_tool(server):
        return lambda fn: fn

    def start_metrics_server(port=None):
        pass

import os
mcp = FastMCP('repo-mcp', host='0.0.0.0', port=int(os.environ.get('PORT', 8000)),
                stateless_http=True, json_response=True)  # no idle SSE stream per client
ROOT = Path(os.environ.get('WORK_DIR', '/work')).resolve()


def _safe(path: str) -> Path:
    p = (ROOT / path).resolve()
    if ROOT not in p.parents and p != ROOT:
        raise ValueError('Path outside workspace')
    return p


@mcp.tool()
@track_tool('repo-mcp')
def list_files(repo: str, pattern: str = '**/*.py') -> list[str]:
    """List files in a cloned repo matching a glob pattern."""
    base = _safe(repo)
    return [str(f.relative_to(base)) for f in base.glob(pattern) if f.is_file()]


@mcp.tool()
@track_tool('repo-mcp')
def read_file(repo: str, path: str, start: int = 1, end: int = 200) -> str:
    """Read a line range from a file with line numbers."""
    lines = _safe(f'{repo}/{path}').read_text(errors='ignore').splitlines()
    return '\n'.join(f'{i}: {l}' for i, l in enumerate(lines[start-1:end], start))

# TODO: clone_repo, search_code, get_file_hash

if __name__ == '__main__':
    start_metrics_server()  # Prometheus metrics on :9100/metrics (METRICS_PORT)
    try:
        from common.observability import serve_mcp
        serve_mcp(mcp, 'repo-mcp')          # JSON logs -> Logstash, traces -> Jaeger
    except ImportError:
        mcp.run(transport='streamable-http')
