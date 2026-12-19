"""Общие вспомогательные функции роутеров."""

from __future__ import annotations

import re

from fastapi import Request


def get_client_name(request: Request, default: str = "web") -> str:
    """Имя клиента из заголовка X-Client-Name (web / api / mcp / telegram и т. п.)."""
    raw = request.headers.get("X-Client-Name", "")
    cleaned = re.sub(r"[^a-zA-Z0-9_.-]", "", raw)[:32]
    return cleaned or default
