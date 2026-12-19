"""Конфигурация приложения (12-factor, переменные окружения / .env)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Приложение
    app_name: str = "AI Knowledge Assistant"
    app_version: str = "1.0.0"
    app_env: str = "development"
    app_secret_key: str = "dev-only-secret-key-change-me-please-32chars"
    access_token_expire_minutes: int = 720
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    demo_mode: bool = True

    # База данных
    database_url: str = "postgresql+asyncpg://aika:aika@127.0.0.1:55432/aika"

    # Ollama
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_llm_model: str = "registry.ollama.com/library/qwen3.5:9b-q4_K_M"
    ollama_embed_model: str = "bge-m3"
    ollama_request_timeout: int = 240
    ollama_think: bool = False
    embedding_dim: int = 1024

    # RAG / поиск
    chunk_size: int = 1200
    chunk_overlap: int = 180
    rag_top_k: int = 5
    search_top_k: int = 8
    rag_min_similarity: float = 0.56
    hybrid_vector_weight: float = 0.75
    hybrid_keyword_weight: float = 0.25
    max_context_chars: int = 9000
    max_history_messages: int = 6

    # Документы
    upload_dir: str = "./data/uploads"
    max_upload_mb: int = 25

    # Первичная инициализация
    seed_admin_email: str = "admin@company.ru"
    seed_admin_password: str = "Admin123!"

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path.resolve()

    @property
    def frontend_dist(self) -> Path:
        return PROJECT_ROOT / "frontend" / "dist"

    @property
    def golden_dataset_path(self) -> Path:
        return Path(__file__).resolve().parent / "data" / "golden_dataset.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
