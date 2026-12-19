"""Загрузка и индексация демонстрационных документов.

Запуск (из каталога backend, при запущенных PostgreSQL и Ollama):
    python -m app.seed_demo
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

from sqlalchemy import select

from app.config import PROJECT_ROOT, get_settings
from app.database import SessionLocal, engine
from app.demo_data import DEMO_DOCUMENTS, DEMO_USERS
from app.domain import AclSubjectType, DocStatus
from app.models import Document, DocumentAcl, User
from app.services.ingest import ingest_document
from app.services.text_processing import sha256_bytes

settings = get_settings()


async def seed_demo_documents() -> list[tuple[str, str, int, str | None]]:
    results: list[tuple[str, str, int, str | None]] = []
    settings.upload_path.mkdir(parents=True, exist_ok=True)

    async with SessionLocal() as db:
        owner_ids: dict[str, uuid.UUID] = {}
        for spec in DEMO_USERS:
            email = str(spec["email"]).lower()
            user_id = (await db.execute(select(User.id).where(User.email == email))).scalar_one_or_none()
            if user_id is not None:
                owner_ids[email] = user_id
        if not owner_ids:
            raise RuntimeError("Сначала создайте пользователей: python -m app.seed")
        fallback_owner = owner_ids.get(settings.seed_admin_email.lower()) or next(iter(owner_ids.values()))

        for spec in DEMO_DOCUMENTS:
            file_path = PROJECT_ROOT / spec["path"]
            title = spec["title"]
            if not file_path.exists():
                results.append((title, "missing_file", 0, f"Не найден файл {spec['path']}"))
                continue

            data = file_path.read_bytes()
            digest = sha256_bytes(data)
            existing = (await db.execute(select(Document).where(Document.sha256 == digest))).scalar_one_or_none()
            if existing is not None and existing.status == DocStatus.READY.value:
                results.append((title, existing.status, existing.chunk_count, existing.error_message))
                continue

            if existing is not None:
                # Индексация прервалась или не удалась (например, Ollama была недоступна) — повторяем.
                document_id = existing.id
            else:
                ext = file_path.suffix.lower()
                stored_filename = f"{uuid.uuid4().hex}{ext}"
                (settings.upload_path / stored_filename).write_bytes(data)
                owner_id = owner_ids.get(str(spec["owner_email"]).lower(), fallback_owner)
                document = Document(
                    title=title,
                    original_filename=file_path.name,
                    stored_filename=stored_filename,
                    file_ext=ext,
                    mime_type={
                        ".pdf": "application/pdf",
                        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        ".txt": "text/plain; charset=utf-8",
                    }[ext],
                    size_bytes=len(data),
                    sha256=digest,
                    description=spec.get("description"),
                    visibility=spec["visibility"],
                    owner_id=owner_id,
                    status=DocStatus.UPLOADED.value,
                )
                db.add(document)
                await db.flush()
                if spec["visibility"] == "restricted":
                    for department in spec.get("departments", []):
                        db.add(
                            DocumentAcl(
                                document_id=document.id,
                                subject_type=AclSubjectType.DEPARTMENT.value,
                                subject_value=department,
                            )
                        )
                    for role in spec.get("roles", []):
                        db.add(
                            DocumentAcl(
                                document_id=document.id,
                                subject_type=AclSubjectType.ROLE.value,
                                subject_value=role,
                            )
                        )
                await db.commit()
                document_id = document.id

            await ingest_document(document_id)

            async with SessionLocal() as check_db:
                done = await check_db.get(Document, document_id)
                if done is None:
                    results.append((title, "missing", 0, "Документ не найден после индексации"))
                else:
                    results.append((title, done.status, done.chunk_count, done.error_message))
    return results


async def _main() -> None:
    results = await seed_demo_documents()
    failed = 0
    for title, status_value, chunks, error in results:
        print(f"[{status_value:>8}] {title} — {chunks} чанк(ов)" + (f" — {error}" if error and status_value == "failed" else ""))
        if status_value == "failed":
            failed += 1
    await engine.dispose()
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(_main())
