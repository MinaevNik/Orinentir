"""Юнит-тесты вспомогательных функций MCP-сервера (без запуска транспорта)."""

from __future__ import annotations

import httpx
import pytest

from app import mcp_server


@pytest.mark.parametrize(
    ("value", "expected"),
    [(5, 5), (1, 1), (0, 1), (-10, 1), (20, 20), (100, 20), ("7", 7), ("abc", 5), (None, 5)],
)
def test_clamp_top_k(value: object, expected: int) -> None:
    assert mcp_server._clamp_top_k(value) == expected  # type: ignore[arg-type]


def test_error_detail_extracts_fastapi_detail() -> None:
    response = httpx.Response(401, json={"detail": "Неверный email или пароль"})
    assert mcp_server._error_detail(response) == "Неверный email или пароль"

    validation = httpx.Response(422, json={"detail": [{"msg": "Field required"}, {"msg": "Bad value"}]})
    assert mcp_server._error_detail(validation) == "Field required; Bad value"

    plain = httpx.Response(500, text="Internal Server Error")
    assert mcp_server._error_detail(plain) == "Internal Server Error"


def test_mcp_server_registers_three_tools() -> None:
    names = {tool.name for tool in mcp_server.mcp._tool_manager.list_tools()}
    assert {"search_knowledge_base", "ask_knowledge_base", "list_available_documents"} <= names
