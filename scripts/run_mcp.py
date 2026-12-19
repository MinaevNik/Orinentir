"""Запуск MCP-сервера из корня проекта: python scripts/run_mcp.py [--transport stdio|streamable-http]."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from app.mcp_server import run  # noqa: E402

if __name__ == "__main__":
    run()
