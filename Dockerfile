# CodeGuardian AI - one image for every service; SERVICE selects what runs (infra/start.sh).
# Small base, non-root user, pinned dependencies, no secrets, health endpoint (HTTP services).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Secret scanner for analysis-mcp
ARG GITLEAKS_VERSION=8.30.1
RUN curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" \
    | tar -xz -C /usr/local/bin gitleaks && gitleaks version

WORKDIR /app
COPY requirements-lock.txt .
RUN pip install -r requirements-lock.txt
COPY . .
RUN useradd -m -u 10001 appuser && mkdir -p /work /data && chown -R appuser /app /work /data
USER appuser

ENV WORK_DIR=/work PORT=8000 MEMORY_DB=/data/memory.db CHECKPOINT_DB=/data/checkpoints.db \
    REPORTS_DIR=/data/reports SERVICE=orchestrator
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD sh -c 'curl -fs http://localhost:8000/health || [ "${SERVICE%-mcp}" != "$SERVICE" ]'
CMD ["sh", "/app/infra/start.sh"]
