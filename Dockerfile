# syntax=docker/dockerfile:1.7
# ── Этап 1: сборка React-интерфейса ─────────────────────────────────────────
FROM node:22-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ── Этап 2: Python-приложение (FastAPI + MCP) ───────────────────────────────
FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/backend \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# uv для воспроизводимой установки зависимостей из uv.lock
COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /uvx /bin/

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY backend ./backend
COPY samples ./samples
COPY scripts/run_mcp.py ./scripts/run_mcp.py
COPY docker/entrypoint.sh /entrypoint.sh
COPY --from=frontend /build/frontend/dist ./frontend/dist

RUN mkdir -p /app/data/uploads && chmod +x /entrypoint.sh

EXPOSE 8000 8765

HEALTHCHECK --interval=20s --timeout=5s --start-period=60s --retries=6 \
    CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

ENTRYPOINT ["/entrypoint.sh"]
