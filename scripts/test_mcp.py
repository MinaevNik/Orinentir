"""Интеграционная проверка MCP-сервера через stdio (MCP-клиент → сервер → REST API)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
PYTHON = str(VENV_PYTHON if VENV_PYTHON.exists() else Path(sys.executable))

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


def _text(result) -> str:
    parts = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text is not None:
            parts.append(text)
    return "\n".join(parts)


async def main() -> int:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["AIKA_API_URL"] = "http://127.0.0.1:8000"
    env["AIKA_MCP_EMAIL"] = "employee@company.ru"
    env["AIKA_MCP_PASSWORD"] = "User12345!"

    params = StdioServerParameters(
        command=PYTHON,
        args=[str(ROOT / "scripts" / "run_mcp.py")],
        env=env,
        cwd=str(ROOT),
    )

    failures: list[str] = []
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init = await session.initialize()
            print("server:", init.server_info.name, getattr(init.server_info, "version", ""))
            tools = await session.list_tools()
            names = [tool.name for tool in tools.tools]
            print("tools:", names)
            for expected in ("search_knowledge_base", "ask_knowledge_base", "list_available_documents"):
                if expected not in names:
                    failures.append(f"нет инструмента {expected}")

            docs_res = await session.call_tool("list_available_documents", {})
            docs_text = _text(docs_res)
            print("list_available_documents:", docs_text[:500].replace("\n", " "))
            docs = json.loads(docs_text)
            if docs.get("total") != 3:
                failures.append(f"employee должен видеть 3 документа, получено {docs.get('total')}")

            search_res = await session.call_tool("search_knowledge_base", {"query": "отпуск календарных дней", "top_k": 3})
            search_text = _text(search_res)
            print("search_knowledge_base:", search_text[:600].replace("\n", " "))
            search = json.loads(search_text)
            titles = [item["document"] for item in search.get("results", [])]
            if not any("отпуска" in title for title in titles):
                failures.append(f"поиск не вернул регламент отпусков: {titles}")

            ask_res = await session.call_tool(
                "ask_knowledge_base",
                {"question": "Какой лимит компенсации такси в командировке?", "top_k": 5},
            )
            ask_text = _text(ask_res)
            print("ask_knowledge_base (restricted):", ask_text[:500].replace("\n", " "))
            ask = json.loads(ask_text)
            if ask.get("status") != "no_context":
                failures.append(f"для сотрудника ограниченный вопрос должен дать no_context, получено {ask.get('status')}")

            ask_public_res = await session.call_tool(
                "ask_knowledge_base",
                {"question": "Сколько календарных дней составляет ежегодный основной оплачиваемый отпуск?", "top_k": 5},
            )
            ask_public_text = _text(ask_public_res)
            print("ask_knowledge_base (public):", ask_public_text[:700].replace("\n", " "))
            ask_public = json.loads(ask_public_text)
            if ask_public.get("status") != "success" or "28" not in (ask_public.get("answer") or ""):
                failures.append("публичный вопрос не дал корректный ответ через MCP")

    print("MCP FAILURES:", failures if failures else "none")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
