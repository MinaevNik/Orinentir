"""Документы: загрузка, список с учётом ACL, чанки, оригинал файла, права доступа, переиндексация."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.database import get_db
from app.dependencies import get_current_user, require_uploader
from app.domain import (
    ALLOWED_EXTENSIONS,
    DEPARTMENT_CODES,
    MIME_TYPES,
    ROLE_LABELS,
    AclSubjectType,
    DocStatus,
    Role,
    Visibility,
)
from app.models import Document, DocumentAcl, DocumentChunk, User
from app.schemas import AclEntryOut, AclUpdate, ChunkOut, DocumentOut
from app.services.access import accessible_documents_condition, can_access_document, can_manage_document
from app.services.ingest import ingest_document
from app.services.tasks import spawn
from app.services.text_processing import sha256_bytes

router = APIRouter(prefix="/api/documents", tags=["documents"])
settings = get_settings()


def _doc_loader(document_id: uuid.UUID, populate_existing: bool = False):
    stmt = (
        select(Document)
        .options(selectinload(Document.owner), selectinload(Document.acl_entries))
        .where(Document.id == document_id)
    )
    if populate_existing:
        stmt = stmt.execution_options(populate_existing=True)
    return stmt


async def _load_document(db: AsyncSession, document_id: uuid.UUID, populate_existing: bool = False) -> Document | None:
    return (await db.execute(_doc_loader(document_id, populate_existing))).scalar_one_or_none()


async def _get_accessible_document(db: AsyncSession, document_id: uuid.UUID, user: User) -> Document:
    document = await _load_document(db, document_id)
    if document is None or not can_access_document(user, document):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Документ не найден")
    return document


def _to_out(document: Document, user: User) -> DocumentOut:
    acl = sorted(
        (AclEntryOut(subject_type=entry.subject_type, subject_value=entry.subject_value) for entry in document.acl_entries),
        key=lambda entry: (entry.subject_type, entry.subject_value),
    )
    return DocumentOut(
        id=document.id,
        title=document.title,
        original_filename=document.original_filename,
        file_ext=document.file_ext,
        mime_type=document.mime_type,
        size_bytes=document.size_bytes,
        description=document.description,
        visibility=document.visibility,
        owner_id=document.owner_id,
        owner_name=document.owner.full_name if document.owner else "—",
        status=document.status,
        error_message=document.error_message,
        page_count=document.page_count,
        chunk_count=document.chunk_count,
        embedding_model=document.embedding_model,
        processed_at=document.processed_at,
        created_at=document.created_at,
        updated_at=document.updated_at,
        acl=acl,
        can_manage=can_manage_document(user, document),
    )


def _parse_multi(raw: str | None) -> list[str]:
    if not raw:
        return []
    raw = raw.strip()
    if not raw:
        return []
    if raw.startswith("["):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = []
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    return [part.strip() for part in re.split(r"[,;\n]", raw) if part.strip()]


def _validate_acl_values(departments: list[str], roles: list[str], user_ids: list[str] | None = None) -> None:
    unknown_departments = sorted(set(departments) - DEPARTMENT_CODES)
    if unknown_departments:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Неизвестные подразделения: {', '.join(unknown_departments)}",
        )
    unknown_roles = sorted(set(roles) - set(ROLE_LABELS))
    if unknown_roles:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Неизвестные роли: {', '.join(unknown_roles)}",
        )


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DocumentOut]:
    stmt = (
        select(Document)
        .options(selectinload(Document.owner), selectinload(Document.acl_entries))
        .where(accessible_documents_condition(user))
        .order_by(Document.created_at.desc())
    )
    documents = (await db.execute(stmt)).scalars().unique().all()
    return [_to_out(document, user) for document in documents]


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    title: str = Form(""),
    description: str = Form(""),
    visibility: str = Form("public"),
    departments: str = Form(""),
    roles: str = Form(""),
    user: User = Depends(require_uploader),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    if not file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Не указано имя файла")
    safe_name = Path(file.filename.replace("\\", "/")).name.strip()
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Поддерживаются только файлы PDF, DOCX и TXT",
        )
    if visibility not in {Visibility.PUBLIC.value, Visibility.RESTRICTED.value}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Некорректный режим доступа")

    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Файл пустой")
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Файл превышает лимит {settings.max_upload_mb} МБ",
        )

    digest = sha256_bytes(data)
    existing = (
        await db.execute(select(Document).options(selectinload(Document.acl_entries)).where(Document.sha256 == digest))
    ).scalar_one_or_none()
    if existing is not None:
        if can_access_document(user, existing):
            detail = f"Документ с таким содержимым уже загружен: «{existing.title}»"
        else:
            detail = "Документ с таким содержимым уже существует в базе знаний"
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)

    department_list = _parse_multi(departments)
    role_list = _parse_multi(roles)
    _validate_acl_values(department_list, role_list)

    clean_title = re.sub(r"[\x00-\x1f\x7f]+", " ", title).strip() or Path(safe_name).stem
    clean_title = clean_title[:220]
    clean_description = description.strip()[:2000] or None

    stored_filename = f"{uuid.uuid4().hex}{ext}"
    settings.upload_path.mkdir(parents=True, exist_ok=True)
    stored_path = settings.upload_path / stored_filename
    await asyncio.to_thread(stored_path.write_bytes, data)

    document = Document(
        title=clean_title,
        original_filename=safe_name[:255],
        stored_filename=stored_filename,
        file_ext=ext,
        mime_type=MIME_TYPES[ext],
        size_bytes=len(data),
        sha256=digest,
        description=clean_description,
        visibility=visibility,
        owner_id=user.id,
        status=DocStatus.UPLOADED.value,
    )
    db.add(document)
    try:
        await db.flush()
        if visibility == Visibility.RESTRICTED.value:
            for code in sorted(set(department_list)):
                db.add(
                    DocumentAcl(
                        document_id=document.id,
                        subject_type=AclSubjectType.DEPARTMENT.value,
                        subject_value=code,
                    )
                )
            for role in sorted(set(role_list)):
                db.add(
                    DocumentAcl(
                        document_id=document.id,
                        subject_type=AclSubjectType.ROLE.value,
                        subject_value=role,
                    )
                )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        stored_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Документ с таким содержимым уже загружен",
        ) from None
    except Exception:
        await db.rollback()
        stored_path.unlink(missing_ok=True)
        raise

    document_id = document.id
    spawn(ingest_document(document_id))
    loaded = await _load_document(db, document_id, populate_existing=True)
    assert loaded is not None
    return _to_out(loaded, user)


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    document = await _get_accessible_document(db, document_id, user)
    return _to_out(document, user)


@router.get("/{document_id}/chunks", response_model=list[ChunkOut])
async def get_document_chunks(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ChunkOut]:
    await _get_accessible_document(db, document_id, user)
    stmt = (
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document_id)
        .order_by(DocumentChunk.chunk_index)
    )
    chunks = (await db.execute(stmt)).scalars().all()
    return [ChunkOut.model_validate(chunk) for chunk in chunks]


@router.get("/{document_id}/file")
async def download_document_file(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    document = await _get_accessible_document(db, document_id, user)
    path = settings.upload_path / document.stored_filename
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Файл отсутствует в хранилище")
    ascii_fallback = re.sub(r"[^A-Za-z0-9_.-]", "_", document.original_filename) or f"document{document.file_ext}"
    disposition = f"inline; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quote(document.original_filename)}"
    return FileResponse(path, media_type=document.mime_type, headers={"Content-Disposition": disposition})


@router.patch("/{document_id}/access", response_model=DocumentOut)
async def update_document_access(
    document_id: uuid.UUID,
    payload: AclUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    document = await _get_accessible_document(db, document_id, user)
    if not can_manage_document(user, document):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Управлять доступом может только владелец или администратор")
    _validate_acl_values(payload.departments, payload.roles)

    user_id_values = [str(item) for item in payload.user_ids]
    if payload.user_ids:
        existing_ids = set(
            (await db.execute(select(User.id).where(User.id.in_(payload.user_ids)))).scalars().all()
        )
        missing = [str(item) for item in payload.user_ids if item not in existing_ids]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Некоторые пользователи из списка доступа не найдены",
            )

    await db.execute(delete(DocumentAcl).where(DocumentAcl.document_id == document_id))
    await db.flush()
    if payload.visibility == Visibility.RESTRICTED.value:
        entries: list[DocumentAcl] = []
        for code in sorted(set(payload.departments)):
            entries.append(
                DocumentAcl(
                    document_id=document_id,
                    subject_type=AclSubjectType.DEPARTMENT.value,
                    subject_value=code,
                )
            )
        for role in sorted(set(payload.roles)):
            entries.append(
                DocumentAcl(
                    document_id=document_id,
                    subject_type=AclSubjectType.ROLE.value,
                    subject_value=role,
                )
            )
        for user_id_value in sorted(set(user_id_values)):
            entries.append(
                DocumentAcl(
                    document_id=document_id,
                    subject_type=AclSubjectType.USER.value,
                    subject_value=user_id_value,
                )
            )
        db.add_all(entries)
    document.visibility = payload.visibility
    document.updated_at = datetime.now(UTC)
    await db.commit()

    loaded = await _load_document(db, document_id, populate_existing=True)
    assert loaded is not None
    return _to_out(loaded, user)


@router.post("/{document_id}/reindex", response_model=DocumentOut)
async def reindex_document(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    document = await _get_accessible_document(db, document_id, user)
    if not can_manage_document(user, document):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Переиндексация доступна только владельцу или администратору")
    if document.status in {DocStatus.PROCESSING.value, DocStatus.UPLOADED.value}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Документ уже обрабатывается")
    document.status = DocStatus.UPLOADED.value
    document.error_message = None
    document.updated_at = datetime.now(UTC)
    await db.commit()
    spawn(ingest_document(document_id))
    loaded = await _load_document(db, document_id, populate_existing=True)
    assert loaded is not None
    return _to_out(loaded, user)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    document = await _get_accessible_document(db, document_id, user)
    if not can_manage_document(user, document):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Удалить документ может только владелец или администратор")
    stored_path = settings.upload_path / document.stored_filename
    await db.delete(document)
    await db.commit()
    stored_path.unlink(missing_ok=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
