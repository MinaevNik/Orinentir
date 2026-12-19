"""Семантический/гибридный поиск с журналированием запроса."""

from __future__ import annotations

import logging
import time
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain import QueryKind, QueryStatus
from app.models import QueryLog, User
from app.services.ollama import OllamaClient, get_ollama
from app.services.retrieval import RetrievedChunk, search_chunks

logger = logging.getLogger(__name__)


async def search_knowledge_base(
    db: AsyncSession,
    user: User,
    query: str,
    *,
    top_k: int | None = None,
    mode: str = "hybrid",
    document_ids: list[uuid.UUID] | None = None,
    client: str = "web",
    ollama: OllamaClient | None = None,
) -> tuple[list[RetrievedChunk], int, uuid.UUID | None]:
    """Возвращает (результаты, задержка в мс, id записи журнала)."""
    settings = get_settings()
    top_k = top_k or settings.search_top_k
    ollama = ollama or get_ollama()
    started = time.perf_counter()

    try:
        results = await search_chunks(
            db,
            user,
            query,
            top_k=top_k,
            mode=mode,
            document_ids=document_ids,
            ollama=ollama,
        )
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        await db.rollback()
        try:
            db.add(
                QueryLog(
                    user_id=user.id,
                    kind=QueryKind.SEARCH.value,
                    client=client,
                    question=query,
                    answer=None,
                    model=ollama.embed_model,
                    sources=[],
                    latency_ms=latency_ms,
                    status=QueryStatus.ERROR.value,
                    error=(str(exc) or exc.__class__.__name__)[:1000],
                )
            )
            await db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Не удалось записать ошибочный поисковый запрос в журнал")
            await db.rollback()
        raise

    latency_ms = int((time.perf_counter() - started) * 1000)
    sources = [chunk.to_dict(index=index) for index, chunk in enumerate(results, start=1)]
    top_score = round(max(chunk.semantic_score for chunk in results), 4) if results else None
    log = QueryLog(
        user_id=user.id,
        kind=QueryKind.SEARCH.value,
        client=client,
        question=query,
        answer=None,
        model=ollama.embed_model,
        sources=sources,
        latency_ms=latency_ms,
        top_score=top_score,
        status=QueryStatus.SUCCESS.value if results else QueryStatus.NO_CONTEXT.value,
    )
    db.add(log)
    await db.commit()
    return results, latency_ms, log.id
