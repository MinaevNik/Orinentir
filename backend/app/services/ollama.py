"""Асинхронный клиент Ollama: эмбеддинги (/api/embed) и генерация (/api/chat)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings, get_settings


class OllamaError(RuntimeError):
    """Понятная пользователю ошибка взаимодействия с Ollama."""


@dataclass(slots=True)
class ChatResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    total_ms: int
    model: str


def normalize_model_name(name: str) -> str:
    value = name.strip().lower()
    for prefix in ("registry.ollama.com/library/", "registry.ollama.ai/library/", "library/"):
        if value.startswith(prefix):
            value = value[len(prefix) :]
    if ":" not in value:
        value += ":latest"
    return value


def model_is_available(configured: str, available: list[str]) -> bool:
    target = normalize_model_name(configured)
    return any(normalize_model_name(item) == target for item in available)


class OllamaClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.ollama_base_url.rstrip("/")
        self.llm_model = self.settings.ollama_llm_model
        self.embed_model = self.settings.ollama_embed_model
        self.timeout = self.settings.ollama_request_timeout
        self.think = self.settings.ollama_think

    async def _post(self, path: str, payload: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout or self.timeout, connect=5.0)) as client:
                response = await client.post(url, json=payload)
        except httpx.TimeoutException as exc:
            raise OllamaError(
                f"Ollama не ответила за отведённое время ({int(timeout or self.timeout)} с). "
                "Попробуйте ещё раз или выберите модель поменьше."
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaError(
                f"Не удалось подключиться к Ollama по адресу {self.base_url}. "
                "Проверьте, что сервис Ollama запущен."
            ) from exc

        if response.status_code >= 400:
            detail = response.text
            try:
                body = response.json()
                detail = body.get("error") or body.get("detail") or detail
            except ValueError:
                pass
            raise OllamaError(f"Ollama вернула ошибку {response.status_code}: {str(detail)[:300]}")
        try:
            return response.json()
        except ValueError as exc:
            raise OllamaError("Ollama вернула некорректный ответ") from exc

    async def health(self) -> dict[str, Any]:
        """Проверяет доступность Ollama и наличие настроенных моделей."""
        url = f"{self.base_url}/api/tags"
        available: list[str] = []
        ok = False
        detail: str | None = None
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=2.0)) as client:
                response = await client.get(url)
            response.raise_for_status()
            data = response.json()
            available = [str(item.get("name", "")) for item in data.get("models", []) if item.get("name")]
            ok = True
        except httpx.HTTPError as exc:
            detail = f"Ollama недоступна по адресу {self.base_url}: {type(exc).__name__}"

        return {
            "ok": ok,
            "detail": detail,
            "llm_model": {"configured": self.llm_model, "available": model_is_available(self.llm_model, available)},
            "embed_model": {
                "configured": self.embed_model,
                "available": model_is_available(self.embed_model, available),
            },
            "available_models": available,
        }

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Возвращает эмбеддинги для списка текстов, отправляя их батчами."""
        if not texts:
            return []
        vectors: list[list[float]] = []
        batch_size = 16
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            data = await self._post(
                "/api/embed",
                {"model": self.embed_model, "input": batch, "truncate": True, "keep_alive": "10m"},
            )
            embeddings = data.get("embeddings")
            if not embeddings and "embedding" in data:
                embeddings = [data["embedding"]]
            if not isinstance(embeddings, list) or len(embeddings) != len(batch):
                raise OllamaError("Ollama вернула неожиданное количество эмбеддингов")
            for vector in embeddings:
                if not isinstance(vector, list) or len(vector) != self.settings.embedding_dim:
                    actual = len(vector) if isinstance(vector, list) else "?"
                    raise OllamaError(
                        f"Размерность эмбеддингов модели «{self.embed_model}» ({actual}) не совпадает "
                        f"с EMBEDDING_DIM={self.settings.embedding_dim}. Измените EMBEDDING_DIM и переиндексируйте документы."
                    )
                vectors.append([float(x) for x in vector])
        return vectors

    async def embed_one(self, text: str) -> list[float]:
        vectors = await self.embed([text])
        return vectors[0]

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        num_predict: int = 900,
        response_format: str | None = None,
    ) -> ChatResult:
        payload: dict[str, Any] = {
            "model": self.llm_model,
            "messages": messages,
            "stream": False,
            "keep_alive": "10m",
            "think": self.think,
            "options": {"temperature": temperature, "num_predict": num_predict, "top_p": 0.9},
        }
        if response_format:
            payload["format"] = response_format
        data = await self._post("/api/chat", payload)
        message = data.get("message") or {}
        content = (message.get("content") or "").strip()
        if not content:
            raise OllamaError("Ollama вернула пустой ответ")
        return ChatResult(
            content=content,
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            completion_tokens=int(data.get("eval_count") or 0),
            total_ms=int((data.get("total_duration") or 0) / 1_000_000),
            model=str(data.get("model") or self.llm_model),
        )


_client: OllamaClient | None = None


def get_ollama() -> OllamaClient:
    global _client
    if _client is None:
        _client = OllamaClient()
    return _client


def reset_ollama_client() -> None:
    """Используется в тестах после изменения настроек."""
    global _client
    _client = None
