"""Юнит-тесты клиента Ollama без сетевых запросов."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.services.ollama import (
    OllamaClient,
    OllamaError,
    model_is_available,
    normalize_model_name,
)


def _client(dim: int = 4) -> OllamaClient:
    settings = Settings(
        _env_file=None,
        ollama_base_url="http://ollama.test:11434",
        ollama_llm_model="test-llm:latest",
        ollama_embed_model="test-embed",
        embedding_dim=dim,
        ollama_request_timeout=5,
    )
    return OllamaClient(settings)


def test_normalize_model_name() -> None:
    assert normalize_model_name("registry.ollama.com/library/qwen3.5:9b-q4_K_M") == "qwen3.5:9b-q4_k_m"
    assert normalize_model_name("registry.ollama.ai/library/qwen3.5:9b-q4_K_M") == "qwen3.5:9b-q4_k_m"
    assert normalize_model_name("library/bge-m3") == "bge-m3:latest"
    assert normalize_model_name("bge-m3") == "bge-m3:latest"
    assert normalize_model_name(" BGE-M3:LATEST ") == "bge-m3:latest"


def test_model_is_available_matches_registry_and_tags() -> None:
    available = ["qwen3.5:9b-q4_K_M", "bge-m3:latest"]
    assert model_is_available("registry.ollama.com/library/qwen3.5:9b-q4_K_M", available) is True
    assert model_is_available("bge-m3", available) is True
    assert model_is_available("nomic-embed-text", available) is False
    assert model_is_available("qwen3.5:latest", available) is False


@pytest.mark.asyncio
async def test_embed_returns_vectors_and_splits_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(dim=4)
    calls: list[dict] = []

    async def fake_post(path: str, payload: dict, timeout: float | None = None) -> dict:
        calls.append(payload)
        return {"embeddings": [[0.1, 0.2, 0.3, 0.4] for _ in payload["input"]]}

    monkeypatch.setattr(client, "_post", fake_post)
    vectors = await client.embed([f"текст {i}" for i in range(20)])

    assert len(vectors) == 20
    assert len(calls) == 2
    assert [len(call["input"]) for call in calls] == [16, 4]
    assert all(call["model"] == "test-embed" for call in calls)


@pytest.mark.asyncio
async def test_embed_rejects_wrong_dimension(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(dim=4)

    async def fake_post(path: str, payload: dict, timeout: float | None = None) -> dict:
        return {"embeddings": [[0.1, 0.2, 0.3]]}

    monkeypatch.setattr(client, "_post", fake_post)
    with pytest.raises(OllamaError) as exc_info:
        await client.embed(["текст"])
    assert "EMBEDDING_DIM=4" in str(exc_info.value)


@pytest.mark.asyncio
async def test_embed_rejects_wrong_count(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(dim=4)

    async def fake_post(path: str, payload: dict, timeout: float | None = None) -> dict:
        return {"embeddings": [[0.1, 0.2, 0.3, 0.4]]}

    monkeypatch.setattr(client, "_post", fake_post)
    with pytest.raises(OllamaError):
        await client.embed(["один", "два"])


@pytest.mark.asyncio
async def test_chat_returns_content_and_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client()

    async def fake_post(path: str, payload: dict, timeout: float | None = None) -> dict:
        assert path == "/api/chat"
        assert payload["stream"] is False
        return {
            "model": "test-llm:latest",
            "message": {"role": "assistant", "content": "  Ответ [1]  "},
            "prompt_eval_count": 120,
            "eval_count": 30,
            "total_duration": 1_500_000_000,
        }

    monkeypatch.setattr(client, "_post", fake_post)
    result = await client.chat([{"role": "user", "content": "Вопрос"}])
    assert result.content == "Ответ [1]"
    assert result.prompt_tokens == 120
    assert result.completion_tokens == 30
    assert result.model == "test-llm:latest"


@pytest.mark.asyncio
async def test_chat_rejects_empty_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client()

    async def fake_post(path: str, payload: dict, timeout: float | None = None) -> dict:
        return {"message": {"content": "   "}}

    monkeypatch.setattr(client, "_post", fake_post)
    with pytest.raises(OllamaError):
        await client.chat([{"role": "user", "content": "Вопрос"}])
