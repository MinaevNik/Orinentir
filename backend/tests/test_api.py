"""Тесты HTTP-слоя FastAPI через ASGI-транспорт (без реальной БД и Ollama)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import PROJECT_ROOT, get_settings
from app.database import get_db
from app.main import app
from app.routers import meta as meta_router


class FakeSession:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        if self.fail:
            raise RuntimeError("database is down")
        return None


class FakeOllama:
    def __init__(self, ok: bool = True, detail: str | None = None) -> None:
        self.ok = ok
        self.detail = detail

    async def health(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "detail": self.detail,
            "llm_model": {"configured": "fake-llm", "available": self.ok},
            "embed_model": {"configured": "fake-embed", "available": self.ok},
            "available_models": ["fake-llm", "fake-embed"] if self.ok else [],
        }


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def _reset_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_meta_returns_demo_accounts_and_directories() -> None:
    async with _client() as client:
        response = await client.get("/api/meta")
    assert response.status_code == 200
    data = response.json()
    assert data["app_name"]
    assert data["version"] == get_settings().app_version
    assert data["departments"] and data["roles"]
    assert data["max_upload_mb"] == get_settings().max_upload_mb
    assert data["embedding_dim"] == get_settings().embedding_dim
    if get_settings().demo_mode:
        emails = {account["email"] for account in data["demo_accounts"]}
        assert {"admin@company.ru", "hr@company.ru", "finance@company.ru", "employee@company.ru"} <= emails


@pytest.mark.asyncio
async def test_health_ok_with_database_and_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    app.dependency_overrides[get_db] = lambda: FakeSession()
    monkeypatch.setattr(meta_router, "get_ollama", lambda: FakeOllama(ok=True))
    async with _client() as client:
        response = await client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["database"] is True and data["ollama"] is True
    assert data["llm_model"]["available"] is True
    assert data["embed_model"]["available"] is True
    assert data["detail"] is None


@pytest.mark.asyncio
async def test_health_degraded_when_ollama_or_database_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    app.dependency_overrides[get_db] = lambda: FakeSession(fail=True)
    monkeypatch.setattr(meta_router, "get_ollama", lambda: FakeOllama(ok=False, detail="Ollama недоступна"))
    async with _client() as client:
        response = await client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    assert data["database"] is False and data["ollama"] is False
    assert "PostgreSQL недоступен" in data["detail"]
    assert "Ollama недоступна" in data["detail"]


@pytest.mark.asyncio
async def test_unknown_api_route_returns_404_json() -> None:
    async with _client() as client:
        response = await client.get("/api/unknown-endpoint")
    assert response.status_code == 404
    assert response.json()["detail"] == "Эндпоинт не найден"


@pytest.mark.asyncio
async def test_login_validation_rejects_bad_email_before_db() -> None:
    async with _client() as client:
        response = await client.post("/api/auth/login", json={"email": "not-an-email", "password": "x"})
        missing = await client.post("/api/auth/login", json={"email": "employee@company.ru"})
    assert response.status_code == 422
    assert missing.status_code == 422


@pytest.mark.asyncio
async def test_unauthorized_access_to_protected_routes() -> None:
    async with _client() as client:
        for method, path in (
            ("GET", "/api/documents"),
            ("GET", "/api/chat/conversations"),
            ("GET", "/api/admin/overview"),
            ("GET", "/api/admin/users"),
        ):
            response = await client.request(method, path)
            assert response.status_code == 401, path


@pytest.mark.asyncio
async def test_security_headers_are_set() -> None:
    async with _client() as client:
        response = await client.get("/api/meta")
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"
    assert response.headers.get("referrer-policy") == "no-referrer"


@pytest.mark.asyncio
async def test_spa_root_and_docs_available() -> None:
    dist_index = PROJECT_ROOT / "frontend" / "dist" / "index.html"
    async with _client() as client:
        root = await client.get("/")
        docs = await client.get("/docs")
    assert root.status_code == 200
    assert docs.status_code == 200
    if dist_index.is_file():
        assert "Ориентир" in root.text
        assert root.headers.get("content-type", "").startswith("text/html")
