"""Гибридный поиск по базе знаний: pgvector (косинусное сходство) + полнотекстовый поиск PostgreSQL.

Результаты двух ранжированных списков объединяются алгоритмом Reciprocal Rank Fusion (RRF).
Доступность документов проверяется в SQL до ранжирования.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import Text, cast, desc, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain import DocStatus
from app.models import Document, DocumentChunk, User
from app.services.access import accessible_documents_condition
from app.services.ollama import OllamaClient, get_ollama

settings = get_settings()

RRF_K = 60


@dataclass(slots=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    file_ext: str
    page_number: int | None
    section_title: str | None
    content: str
    semantic_score: float
    keyword_score: float
    score: float
    match_type: str

    def to_dict(self, *, index: int, cited: bool = False, snippet_limit: int = 1200) -> dict:
        return {
            "index": index,
            "chunk_id": str(self.chunk_id),
            "document_id": str(self.document_id),
            "document_title": self.document_title,
            "file_ext": self.file_ext,
            "page_number": self.page_number,
            "section_title": self.section_title,
            "snippet": self.content[:snippet_limit],
            "score": round(self.score, 6),
            "semantic_score": round(max(self.semantic_score, 0.0), 4),
            "keyword_score": round(self.keyword_score, 4),
            "cited": cited,
        }


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


async def search_chunks(
    db: AsyncSession,
    user: User,
    query: str,
    *,
    top_k: int | None = None,
    mode: str = "hybrid",
    document_ids: list[uuid.UUID] | None = None,
    ollama: OllamaClient | None = None,
) -> list[RetrievedChunk]:
    settings_ = get_settings()
    top_k = top_k or settings_.search_top_k
    ollama = ollama or get_ollama()

    query_vector = await ollama.embed_one(query)

    conditions = [
        accessible_documents_condition(user),
        Document.status == DocStatus.READY.value,
    ]
    if document_ids:
        conditions.append(Document.id.in_(document_ids))

    candidate_limit = max(top_k * 6, 40)

    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    vector_stmt = (
        select(DocumentChunk.id, (1 - distance).label("semantic_score"))
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(*conditions)
        .order_by(distance)
        .limit(candidate_limit)
    )
    vector_rows = (await db.execute(vector_stmt)).all()
    vector_scores: dict[uuid.UUID, float] = {row.id: float(row.semantic_score) for row in vector_rows}
    vector_order = [row.id for row in vector_rows]

    keyword_scores: dict[uuid.UUID, float] = {}
    keyword_order: list[uuid.UUID] = []
    if mode == "hybrid":
        # plainto_tsquery соединяет слова через AND, поэтому для вопросов естественным языком
        # переводим лексемы в OR-запрос: документ релевантен, даже если совпали не все слова вопроса.
        plain_query = func.plainto_tsquery("russian", query)
        or_query_text = func.replace(cast(plain_query, Text), " & ", " | ")
        tsquery = cast(or_query_text, TSQUERY)
        rank = func.ts_rank_cd(DocumentChunk.search_vector, tsquery)
        keyword_stmt = (
            select(DocumentChunk.id, rank.label("keyword_rank"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(*conditions, DocumentChunk.search_vector.op("@@")(tsquery))
            .order_by(desc(rank))
            .limit(candidate_limit)
        )
        keyword_rows = (await db.execute(keyword_stmt)).all()
        keyword_scores = {row.id: float(row.keyword_rank) for row in keyword_rows}
        keyword_order = [row.id for row in keyword_rows]

    vector_rank = {chunk_id: idx + 1 for idx, chunk_id in enumerate(vector_order)}
    keyword_rank = {chunk_id: idx + 1 for idx, chunk_id in enumerate(keyword_order)}
    max_keyword = max(keyword_scores.values(), default=1.0) or 1.0

    weights = {
        "vector": settings_.hybrid_vector_weight if mode == "hybrid" else 1.0,
        "keyword": settings_.hybrid_keyword_weight if mode == "hybrid" else 0.0,
    }

    fused: list[tuple[uuid.UUID, float, float, float, str]] = []
    for chunk_id in set(vector_rank) | set(keyword_rank):
        v_rank = vector_rank.get(chunk_id)
        k_rank = keyword_rank.get(chunk_id)
        semantic = _clamp(vector_scores.get(chunk_id, 0.0), -1.0, 1.0)
        keyword_norm = _clamp(keyword_scores.get(chunk_id, 0.0) / max_keyword, 0.0, 1.0)
        score = 0.0
        if v_rank:
            score += weights["vector"] / (RRF_K + v_rank)
        if k_rank:
            score += weights["keyword"] / (RRF_K + k_rank)
        if v_rank and k_rank:
            match_type = "hybrid"
        elif v_rank:
            match_type = "semantic"
        else:
            match_type = "keyword"
        fused.append((chunk_id, semantic, keyword_norm, score, match_type))

    fused.sort(key=lambda item: item[3], reverse=True)
    selected = fused[:top_k]
    if not selected:
        return []

    selected_ids = [item[0] for item in selected]
    rows_stmt = (
        select(DocumentChunk, Document.title, Document.file_ext)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.id.in_(selected_ids),
            accessible_documents_condition(user),
            Document.status == DocStatus.READY.value,
        )
    )
    rows = (await db.execute(rows_stmt)).all()
    loaded = {chunk.id: (chunk, title, file_ext) for chunk, title, file_ext in rows}

    results: list[RetrievedChunk] = []
    for chunk_id, semantic, keyword_norm, score, match_type in selected:
        entry = loaded.get(chunk_id)
        if entry is None:
            continue
        chunk, title, file_ext = entry
        results.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=title,
                file_ext=file_ext,
                page_number=chunk.page_number,
                section_title=chunk.section_title,
                content=chunk.content,
                semantic_score=round(semantic, 4),
                keyword_score=round(keyword_norm, 4),
                score=round(score, 6),
                match_type=match_type,
            )
        )
    return results
