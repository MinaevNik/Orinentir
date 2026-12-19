"""Служебные эндпоинты: метаданные для UI и health-check."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.demo_data import get_demo_accounts
from app.domain import DEPARTMENTS, ROLE_LABELS
from app.schemas import DemoAccount, HealthOut, MetaOut, OllamaModelHealth
from app.services.ollama import get_ollama

router = APIRouter(prefix="/api", tags=["system"])
settings = get_settings()


@router.get("/meta", response_model=MetaOut)
async def meta() -> MetaOut:
    selected_llm = settings.ollama_llm_model
    return MetaOut(
        app_name=settings.app_name,
        version=settings.app_version,
        demo_mode=settings.demo_mode,
        demo_accounts=[DemoAccount(**account) for account in get_demo_accounts()] if settings.demo_mode else [],
        departments=DEPARTMENTS,
        roles=ROLE_LABELS,
        max_upload_mb=settings.max_upload_mb,
        embedding_dim=settings.embedding_dim,
        rag_top_k=settings.rag_top_k,
        llm_model=selected_llm,
        embed_model=settings.ollama_embed_model,
    )


@router.get("/health", response_model=HealthOut)
async def health(db: AsyncSession = Depends(get_db)) -> HealthOut:
    db_ok = True
    try:
        await db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False

    ollama_health = await get_ollama().health()
    ollama_ok = bool(ollama_health["ok"])
    llm = ollama_health["llm_model"]
    embed = ollama_health["embed_model"]

    issues: list[str] = []
    if not db_ok:
        issues.append("PostgreSQL недоступен")
    if not ollama_ok:
        issues.append(ollama_health.get("detail") or "Ollama недоступна")
    else:
        if not llm["available"]:
            issues.append(f"Модель для ответов «{llm['configured']}» не установлена в Ollama")
        if not embed["available"]:
            issues.append(f"Модель эмбеддингов «{embed['configured']}» не установлена в Ollama")

    healthy = db_ok and ollama_ok and bool(llm["available"]) and bool(embed["available"])
    return HealthOut(
        status="ok" if healthy else "degraded",
        version=settings.app_version,
        database=db_ok,
        ollama=ollama_ok,
        llm_model=OllamaModelHealth(**llm),
        embed_model=OllamaModelHealth(**embed),
        detail="; ".join(issues) if issues else None,
    )
