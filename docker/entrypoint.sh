#!/bin/sh
set -eu

APP_PORT="${APP_PORT:-8000}"
echo "[entrypoint] Ожидание PostgreSQL..."
python - <<'PY'
import asyncio
import os
import sys

import asyncpg

url = os.environ.get("DATABASE_URL", "postgresql+asyncpg://aika:aika@db:5432/aika")
dsn = url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def wait_for_db() -> None:
    last_error: Exception | None = None
    for attempt in range(1, 61):
        try:
            conn = await asyncpg.connect(dsn, timeout=5)
            await conn.execute("SELECT 1")
            await conn.close()
            print(f"[entrypoint] PostgreSQL готов (попытка {attempt})")
            return
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            await asyncio.sleep(2)
    print(f"[entrypoint] Не удалось подключиться к PostgreSQL: {last_error}", file=sys.stderr)
    raise SystemExit(1)


asyncio.run(wait_for_db())
PY

echo "[entrypoint] Миграции Alembic..."
alembic -c alembic.ini upgrade head

if [ "${SEED_ON_START:-true}" = "true" ]; then
    echo "[entrypoint] Базовые данные (администратор)..."
    python -m app.seed || echo "[entrypoint] ВНИМАНИЕ: не удалось создать базовых пользователей — повторите 'python -m app.seed'" >&2
fi

if [ "${SEED_DEMO_DATA:-true}" = "true" ]; then
    echo "[entrypoint] Демонстрационные пользователи и документы..."
    python -m app.seed_demo || echo "[entrypoint] ВНИМАНИЕ: демо-документы проиндексированы не полностью (проверьте Ollama) — повторите 'python -m app.seed_demo'" >&2
fi

echo "[entrypoint] Запуск API на порту ${APP_PORT}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${APP_PORT}" --proxy-headers
