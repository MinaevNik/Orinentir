"""Семантический и гибридный поиск по базе знаний."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models import User
from app.routers.common import get_client_name
from app.schemas import SearchRequest, SearchResponse, SearchResult
from app.services.ollama import OllamaError
from app.services.search import search_knowledge_base

router = APIRouter(prefix="/api/search", tags=["search"])


@router.post("", response_model=SearchResponse)
async def search(
    payload: SearchRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SearchResponse:
    try:
        chunks, latency_ms, query_id = await search_knowledge_base(
            db,
            user,
            payload.query,
            top_k=payload.top_k,
            mode=payload.mode,
            document_ids=payload.document_ids,
            client=get_client_name(request),
        )
    except OllamaError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    results = [
        SearchResult(
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            document_title=chunk.document_title,
            file_ext=chunk.file_ext,
            page_number=chunk.page_number,
            section_title=chunk.section_title,
            snippet=chunk.content[:1500],
            score=chunk.score,
            semantic_score=max(chunk.semantic_score, 0.0),
            keyword_score=chunk.keyword_score,
            match_type=chunk.match_type,
        )
        for chunk in chunks
    ]
    return SearchResponse(
        query=payload.query,
        mode=payload.mode,
        results=results,
        total=len(results),
        latency_ms=latency_ms,
        query_id=query_id,
    )
