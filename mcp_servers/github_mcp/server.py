# github_mcp/server.py (skeleton, Phase 3)
from mcp.server.fastmcp import FastMCP

try:                                   # metrics are optional so tests/evaluate.py run without them
    from common.metrics import start_metrics_server, track_tool
except ImportError:                    # pragma: no cover
    def track_tool(server):
        return lambda fn: fn

    def start_metrics_server(port=None):
        pass

import os
mcp = FastMCP('github-mcp', host='0.0.0.0', port=int(os.environ.get('PORT', 8000)),
                stateless_http=True, json_response=True)  # no idle SSE stream per client

# TODO: get_pr_files, get_pr_diff, create_check_run, update_check_run,
#       submit_review, post_comment  (separate write-scoped token)

if __name__ == '__main__':
    start_metrics_server()  # Prometheus metrics on :9100/metrics (METRICS_PORT)
    try:
        from common.observability import serve_mcp
        serve_mcp(mcp, 'github-mcp')          # JSON logs -> Logstash, traces -> Jaeger
    except ImportError:
        mcp.run(transport='streamable-http')
