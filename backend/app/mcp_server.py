"""Собственный MCP-сервер для поиска по корпоративной базе знаний.

Запуск:
    python scripts/run_mcp.py                      # stdio (Claude Desktop, Cursor, VS Code и др.)
    python scripts/run_mcp.py --transport streamable-http --port 8765

Инструменты:
    search_knowledge_base — семантический/гибридный поиск фрагментов с указанием источников;
    ask_knowledge_base    — готовый RAG-ответ со ссылками на первоисточники;
    list_available_documents — список документов, доступных сервисному пользователю.

Сервер работает через REST API приложения от имени сервисного пользователя (AIKA_MCP_EMAIL /
AIKA_MCP_PASSWORD), поэтому разграничение доступа и журналирование запросов применяются автоматически.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config import PROJECT_ROOT

logger = logging.getLogger("aika.mcp")


class McpSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    aika_api_url: str = "http://127.0.0.1:8000"
    aika_mcp_email: str = "employee@company.ru"
    aika_mcp_password: str = "User12345!"
    aika_mcp_client: str = "mcp"


class KnowledgeApiClient:
    """Мини-клиент REST API с автоматическим входом и повторной авторизацией при 401."""

    def __init__(self, config: McpSettings) -> None:
        self.base_url = config.aika_api_url.rstrip("/")
        self.email = config.aika_mcp_email
        self.password = config.aika_mcp_password
        self.client_name = config.aika_mcp_client
        self._token: str | None = None
        self._lock = asyncio.Lock()

    async def _login(self) -> str:
        async with httpx.AsyncClient(base_url=self.base_url, timeout=httpx.Timeout(30.0, connect=5.0)) as client:
            try:
                response = await client.post(
                    "/api/auth/login", json={"email": self.email, "password": self.password}
                )
            except httpx.HTTPError as exc:
                raise RuntimeError(
                    f"API ассистента недоступен по адресу {self.base_url}. Запустите backend и повторите попытку."
                ) from exc
        if response.status_code >= 400:
            detail = _error_detail(response)
            raise RuntimeError(f"Не удалось авторизоваться в API ассистента: {detail}")
        data = response.json()
        token = data.get("access_token")
        if not token:
            raise RuntimeError("API не вернул access_token")
        self._token = str(token)
        logger.info("MCP-сервер авторизован в API как %s", self.email)
        return self._token

    async def _ensure_token(self) -> str:
        if self._token:
            return self._token
        async with self._lock:
            if self._token is None:
                await self._login()
            return self._token

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        timeout: float = 240.0,
    ) -> Any:
        last_error: str | None = None
        for attempt in range(2):
            token = await self._ensure_token()
            headers = {"Authorization": f"Bearer {token}", "X-Client-Name": self.client_name}
            try:
                async with httpx.AsyncClient(
                    base_url=self.base_url, timeout=httpx.Timeout(timeout, connect=5.0)
                ) as client:
                    response = await client.request(method, path, headers=headers, json=json_body, params=params)
            except httpx.TimeoutException as exc:
                raise RuntimeError("API ассистента не ответил вовремя. Попробуйте повторить запрос.") from exc
            except httpx.HTTPError as exc:
                raise RuntimeError(f"API ассистента недоступен по адресу {self.base_url}") from exc

            if response.status_code == 401 and attempt == 0:
                self._token = None
                continue
            if response.status_code >= 400:
                last_error = _error_detail(response)
                raise RuntimeError(f"API ассистента вернул ошибку {response.status_code}: {last_error}")
            if response.status_code == 204:
                return None
            return response.json()
        raise RuntimeError(last_error or "Не удалось выполнить запрос к API ассистента")


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
        detail = body.get("detail") if isinstance(body, dict) else None
        if isinstance(detail, list):
            return "; ".join(str(item.get("msg", item)) for item in detail if isinstance(item, dict))
        return str(detail or body)
    except ValueError:
        return response.text[:500]


config = McpSettings()
api = KnowledgeApiClient(config)
mcp = MCPServer(
    name="aika-knowledge",
    instructions=(
        "Сервер доступа к корпоративной базе знаний компании. Используйте search_knowledge_base для поиска "
        "фрагментов документов и ask_knowledge_base для получения готового ответа со ссылками на первоисточники. "
        "Учитываются только документы, доступные сервисному пользователю."
    ),
)


def _clamp_top_k(top_k: int) -> int:
    try:
        value = int(top_k)
    except (TypeError, ValueError):
        value = 5
    return max(1, min(value, 20))


@mcp.tool()
async def search_knowledge_base(query: str, top_k: int = 5) -> str:
    """Найти в корпоративной базе знаний фрагменты документов, релевантные запросу.

    Используйте этот инструмент, когда нужно найти первоисточники, точные цитаты, пункты регламентов
    или проверить, что написано в документах компании. Возвращает фрагменты с названием документа,
    страницей/разделом, оценкой смыслового сходства и идентификаторами для дальнейшего цитирования.

    Args:
        query: Поисковый запрос на русском языке (вопрос или ключевые слова).
        top_k: Сколько фрагментов вернуть (от 1 до 20, по умолчанию 5).
    """
    query = (query or "").strip()
    if len(query) < 2:
        raise ValueError("Поисковый запрос должен содержать не менее 2 символов")
    top_k = _clamp_top_k(top_k)
    data = await api.request("POST", "/api/search", json_body={"query": query, "top_k": top_k, "mode": "hybrid"})
    results: list[dict[str, Any]] = []
    for position, item in enumerate(data.get("results", []), start=1):
        results.append(
            {
                "n": position,
                "document": item.get("document_title"),
                "document_id": item.get("document_id"),
                "chunk_id": item.get("chunk_id"),
                "page": item.get("page_number"),
                "section": item.get("section_title"),
                "semantic_similarity_percent": round(float(item.get("semantic_score") or 0) * 100),
                "keyword_match": bool((item.get("keyword_score") or 0) > 0),
                "snippet": (item.get("snippet") or "")[:900],
            }
        )
    payload = {
        "query": query,
        "total": len(results),
        "results": results,
        "latency_ms": data.get("latency_ms"),
        "note": (
            "Показаны только документы, доступные сервисному пользователю MCP. "
            "Если результатов нет, попробуйте переформулировать запрос другими словами."
        ),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
async def ask_knowledge_base(question: str, top_k: int = 5) -> str:
    """Задать вопрос корпоративному ИИ-ассистенту и получить ответ со ссылками на документы.

    Ассистент найдёт релевантные фрагменты доступных документов, сформирует ответ локальной моделью
    и вернёт ссылки на первоисточники. Если в документах нет ответа, ассистент честно сообщит об этом.

    Args:
        question: Вопрос сотрудника на русском языке.
        top_k: Сколько фрагментов использовать как контекст (от 1 до 10, по умолчанию 5).
    """
    question = (question or "").strip()
    if len(question) < 2:
        raise ValueError("Вопрос должен содержать не менее 2 символов")
    top_k = max(1, min(_clamp_top_k(top_k), 10))
    data = await api.request(
        "POST",
        "/api/chat/ask",
        json_body={"question": question, "top_k": top_k},
        timeout=300.0,
    )
    sources = [
        {
            "n": source.get("index"),
            "document": source.get("document_title"),
            "document_id": source.get("document_id"),
            "page": source.get("page_number"),
            "section": source.get("section_title"),
            "cited_in_answer": bool(source.get("cited")),
            "snippet": (source.get("snippet") or "")[:500],
        }
        for source in data.get("sources", [])
    ]
    payload = {
        "question": question,
        "answer": data.get("answer"),
        "status": data.get("status"),
        "model": data.get("model"),
        "latency_ms": data.get("latency_ms"),
        "sources": sources,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
async def list_available_documents() -> str:
    """Показать список документов корпоративной базы знаний, доступных сервисному пользователю MCP.

    Возвращает название, тип файла, количество страниц и фрагментов, описание и режим доступа.
    Содержимое документов не возвращается — для него используйте search_knowledge_base.
    """
    documents = await api.request("GET", "/api/documents")
    items = [
        {
            "id": document.get("id"),
            "title": document.get("title"),
            "file_type": document.get("file_ext"),
            "status": document.get("status"),
            "chunks": document.get("chunk_count"),
            "pages": document.get("page_count"),
            "description": document.get("description"),
            "access": "public" if document.get("visibility") == "public" else "restricted",
        }
        for document in documents
        if document.get("status") == "ready"
    ]
    return json.dumps({"total": len(items), "documents": items}, ensure_ascii=False, indent=2)


def run() -> None:
    parser = argparse.ArgumentParser(description="MCP-сервер базы знаний AI Knowledge Assistant")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default=os.environ.get("AIKA_MCP_TRANSPORT", "stdio"),
        help="Транспорт MCP (по умолчанию stdio)",
    )
    parser.add_argument("--host", default=os.environ.get("AIKA_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("AIKA_MCP_PORT", "8765")))
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        logger.info("MCP streamable-http сервер: http://%s:%s/mcp", args.host, args.port)
        mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    run()
