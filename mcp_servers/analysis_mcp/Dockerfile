# MCP server image. Build context = repository root so 'common/' is included:
#   docker build -f mcp_servers/analysis_mcp/Dockerfile .
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY mcp_servers/analysis_mcp/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY common/ ./common/
COPY mcp_servers/analysis_mcp/ .
RUN useradd -m appuser && mkdir -p /work && chown -R appuser /app /work
USER appuser
# 8000 = MCP streamable-http (/mcp), 9100 = Prometheus /metrics
EXPOSE 8000 9100
HEALTHCHECK --interval=15s --timeout=5s --retries=5 CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:9100/metrics')"
CMD ["python", "server.py"]
