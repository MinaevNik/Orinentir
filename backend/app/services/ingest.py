"""Индексация документа: извлечение текста → чанки → эмбеддинги Ollama → pgvector."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import SessionLocal
from app.domain import DocStatus
from app.models import Document, DocumentChunk
from app.services.ollama import OllamaClient, OllamaError, get_ollama
from app.services.tasks import spawn
from app.services.text_processing import (
    build_embedding_text,
    chunk_sections,
    extract_sections,
)

logger = logging.getLogger(__name__)
settings = get_settings()

EMBED_BATCH_SIZE = 16


async def _mark_failed(document_id: uuid.UUID, error: str) -> None:
    async with SessionLocal() as db:
        document = await db.get(Document, document_id)
        if document is None:
            return
        document.status = DocStatus.FAILED.value
        document.error_message = error[:1000]
        document.updated_at = datetime.now(UTC)
        await db.commit()


async def ingest_document(document_id: uuid.UUID, ollama: OllamaClient | None = None) -> None:
    """Полный цикл индексации. Безопасен для фонового выполнения и повторного запуска."""
    ollama = ollama or get_ollama()

    async with SessionLocal() as db:
        document = await db.get(Document, document_id)
        if document is None:
            return
        document.status = DocStatus.PROCESSING.value
        document.error_message = None
        document.updated_at = datetime.now(UTC)
        await db.commit()
        title = document.title
        file_ext = document.file_ext
        stored_filename = document.stored_filename

    file_path = settings.upload_path / stored_filename

    try:
        if not file_path.exists():
            raise ValueError("Файл документа не найден в хранилище — загрузите его повторно")
        sections, page_count = await asyncio.to_thread(extract_sections, file_path, file_ext)
        if not sections:
            raise ValueError(
                "В документе не найден текст. Если PDF состоит из сканов, требуется OCR — он не поддерживается."
            )
        drafts = chunk_sections(sections, chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap)
        if not drafts:
            raise ValueError("Не удалось выделить текстовые фрагменты для индексации")

        vectors: list[list[float]] = []
        embedding_inputs = [build_embedding_text(draft, title) for draft in drafts]
        for start in range(0, len(embedding_inputs), EMBED_BATCH_SIZE):
            batch = embedding_inputs[start : start + EMBED_BATCH_SIZE]
            vectors.extend(await ollama.embed(batch))
        if len(vectors) != len(drafts):
            raise RuntimeError("Количество эмбеддингов не совпадает с количеством фрагментов")
    except asyncio.CancelledError:
        raise
    except OllamaError as exc:
        logger.warning("Индексация документа %s не удалась (Ollama): %s", document_id, exc)
        await _mark_failed(document_id, str(exc))
        return
    except Exception as exc:  # noqa: BLE001 — ошибку показываем пользователю в карточке документа
        logger.exception("Индексация документа %s не удалась", document_id)
        message = str(exc) or exc.__class__.__name__
        await _mark_failed(document_id, message)
        return

    async with SessionLocal() as db:
        document = await db.get(Document, document_id)
        if document is None:
            return
        now = datetime.now(UTC)
        await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
        db.add_all(
            [
                DocumentChunk(
                    document_id=document_id,
                    chunk_index=index,
                    content=draft.content,
                    page_number=draft.page_number,
                    section_title=draft.section_title,
                    char_count=len(draft.content),
                    embedding=vector,
                )
                for index, (draft, vector) in enumerate(zip(drafts, vectors, strict=True))
            ]
        )
        document.page_count = page_count
        document.chunk_count = len(drafts)
        document.embedding_model = ollama.embed_model
        document.status = DocStatus.READY.value
        document.error_message = None
        document.processed_at = now
        document.updated_at = now
        await db.commit()
        logger.info("Документ %s проиндексирован: %s фрагментов", document_id, len(drafts))


async def resume_pending_ingestions() -> int:
    """После рестарта приложения перезапускает незавершённые индексации."""
    async with SessionLocal() as db:
        rows = await db.execute(
            select(Document.id).where(
                Document.status.in_([DocStatus.UPLOADED.value, DocStatus.PROCESSING.value])
            )
        )
        ids = list(rows.scalars().all())
    for document_id in ids:
        spawn(ingest_document(document_id))
    return len(ids)
