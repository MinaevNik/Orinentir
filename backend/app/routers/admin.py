"""Администрирование: журнал запросов, статистика, обратная связь, оценка качества."""

from __future__ import annotations

import csv
import io
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.database import get_db
from app.dependencies import require_admin
from app.domain import QueryKind, QueryStatus, RunStatus
from app.models import (
    Document,
    DocumentChunk,
    Evaluation,
    EvaluationRun,
    Feedback,
    QueryLog,
    User,
)
from app.schemas import (
    EvaluationOut,
    EvaluationRunDetail,
    EvaluationRunOut,
    FeedbackAdminOut,
    GoldenQuestion,
    OverviewOut,
    QueryLogOut,
    QueryLogPage,
    UserBrief,
)
from app.services.evaluation import (
    load_golden_dataset,
    evaluate_logged_query,
    run_golden_evaluation,
)
from app.services.ollama import OllamaError
from app.services.tasks import spawn

router = APIRouter(prefix="/api/admin", tags=["admin"])
settings = get_settings()


def _log_conditions(
    kind: str | None = None,
    status_filter: str | None = None,
    user_id: uuid.UUID | None = None,
    q: str | None = None,
) -> list[Any]:
    conditions: list[Any] = []
    if kind:
        if kind not in {QueryKind.RAG.value, QueryKind.SEARCH.value}:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Некорректный тип запроса")
        conditions.append(QueryLog.kind == kind)
    if status_filter:
        if status_filter not in {item.value for item in QueryStatus}:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Некорректный статус запроса")
        conditions.append(QueryLog.status == status_filter)
    if user_id:
        conditions.append(QueryLog.user_id == user_id)
    if q and q.strip():
        conditions.append(QueryLog.question.ilike(f"%{q.strip()}%"))
    return conditions


@router.get("/overview", response_model=OverviewOut)
async def overview(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> OverviewOut:
    doc_counts = {
        status_value: int(count)
        for status_value, count in (await db.execute(select(Document.status, func.count()).group_by(Document.status))).all()
    }
    chunks_total = int((await db.execute(select(func.count(DocumentChunk.id)))).scalar_one() or 0)
    users_total = int((await db.execute(select(func.count(User.id)))).scalar_one() or 0)
    users_active = int(
        (await db.execute(select(func.count(User.id)).where(User.is_active.is_(True)))).scalar_one() or 0
    )

    query_counts = {
        (kind, status_value): int(count)
        for kind, status_value, count in (
            await db.execute(select(QueryLog.kind, QueryLog.status, func.count()).group_by(QueryLog.kind, QueryLog.status))
        ).all()
    }
    queries_total = sum(query_counts.values())
    rag_queries = sum(count for (kind, _), count in query_counts.items() if kind == QueryKind.RAG.value)
    search_queries = sum(count for (kind, _), count in query_counts.items() if kind == QueryKind.SEARCH.value)
    error_queries = sum(count for (_, status_value), count in query_counts.items() if status_value == QueryStatus.ERROR.value)
    no_context_queries = sum(
        count for (_, status_value), count in query_counts.items() if status_value == QueryStatus.NO_CONTEXT.value
    )
    avg_latency = (await db.execute(select(func.avg(QueryLog.latency_ms)))).scalar_one()

    feedback_counts = {
        int(rating): int(count)
        for rating, count in (await db.execute(select(Feedback.rating, func.count()).group_by(Feedback.rating))).all()
    }
    feedback_up = feedback_counts.get(1, 0)
    feedback_down = feedback_counts.get(-1, 0)
    satisfaction_rate = (
        round(feedback_up / (feedback_up + feedback_down) * 100, 1) if (feedback_up + feedback_down) else None
    )

    evaluation_rows = (
        await db.execute(select(Evaluation.scores, Evaluation.retrieval_hit))
    ).all()
    aggregates: dict[str, list[float]] = {
        key: [] for key in ("groundedness", "relevance", "completeness", "citation_quality", "overall")
    }
    hits: list[bool] = []
    for scores, retrieval_hit in evaluation_rows:
        scores = scores or {}
        for key in aggregates:
            try:
                value = float(scores.get(key, 0) or 0)
            except (TypeError, ValueError):
                value = 0.0
            if value > 0:
                aggregates[key].append(value)
        if retrieval_hit is not None:
            hits.append(bool(retrieval_hit))

    def avg_of(key: str) -> float | None:
        values = aggregates[key]
        return round(sum(values) / len(values), 2) if values else None

    runs_count = int((await db.execute(select(func.count(EvaluationRun.id)))).scalar_one() or 0)
    last_run_at = (await db.execute(select(func.max(EvaluationRun.created_at)))).scalar_one()

    return OverviewOut(
        documents_total=sum(doc_counts.values()),
        documents_ready=doc_counts.get("ready", 0),
        documents_processing=doc_counts.get("processing", 0) + doc_counts.get("uploaded", 0),
        documents_failed=doc_counts.get("failed", 0),
        chunks_total=chunks_total,
        users_total=users_total,
        users_active=users_active,
        queries_total=queries_total,
        rag_queries=rag_queries,
        search_queries=search_queries,
        error_queries=error_queries,
        no_context_queries=no_context_queries,
        avg_latency_ms=round(float(avg_latency), 1) if avg_latency is not None else None,
        feedback_up=feedback_up,
        feedback_down=feedback_down,
        satisfaction_rate=satisfaction_rate,
        evaluations_count=len(evaluation_rows),
        avg_groundedness=avg_of("groundedness"),
        avg_relevance=avg_of("relevance"),
        avg_completeness=avg_of("completeness"),
        avg_citation_quality=avg_of("citation_quality"),
        avg_overall=avg_of("overall"),
        retrieval_hit_rate=round(sum(1 for hit in hits if hit) / len(hits), 3) if hits else None,
        runs_count=runs_count,
        last_run_at=last_run_at,
    )


@router.get("/logs", response_model=QueryLogPage)
async def list_logs(
    kind: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    user_id: uuid.UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> QueryLogPage:
    conditions = _log_conditions(kind, status_filter, user_id, q)
    total = int((await db.execute(select(func.count(QueryLog.id)).where(*conditions))).scalar_one() or 0)
    stmt = (
        select(QueryLog)
        .options(selectinload(QueryLog.user))
        .where(*conditions)
        .order_by(QueryLog.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    logs = (await db.execute(stmt)).scalars().all()
    return QueryLogPage(
        items=[QueryLogOut.model_validate(log) for log in logs],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/logs/export.csv")
async def export_logs_csv(
    kind: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    user_id: uuid.UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> Response:
    conditions = _log_conditions(kind, status_filter, user_id, q)
    stmt = (
        select(QueryLog)
        .options(selectinload(QueryLog.user))
        .where(*conditions)
        .order_by(QueryLog.created_at.desc())
        .limit(5000)
    )
    logs = (await db.execute(stmt)).scalars().all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "id",
            "created_at",
            "user_email",
            "user_name",
            "kind",
            "client",
            "status",
            "question",
            "answer",
            "model",
            "latency_ms",
            "prompt_tokens",
            "completion_tokens",
            "top_score",
            "error",
            "sources",
        ]
    )
    for log in logs:
        titles = "; ".join(str(source.get("document_title", "")) for source in (log.sources or []))
        writer.writerow(
            [
                str(log.id),
                log.created_at.isoformat() if log.created_at else "",
                log.user.email if log.user else "",
                log.user.full_name if log.user else "",
                log.kind,
                log.client,
                log.status,
                log.question,
                log.answer or "",
                log.model or "",
                log.latency_ms,
                log.prompt_tokens if log.prompt_tokens is not None else "",
                log.completion_tokens if log.completion_tokens is not None else "",
                log.top_score if log.top_score is not None else "",
                log.error or "",
                titles,
            ]
        )
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="query_logs.csv"'},
    )


@router.get("/feedback", response_model=list[FeedbackAdminOut])
async def list_feedback(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[FeedbackAdminOut]:
    feedbacks = (
        await db.execute(
            select(Feedback)
            .options(selectinload(Feedback.user))
            .order_by(Feedback.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    message_ids = [feedback.message_id for feedback in feedbacks]
    log_by_message: dict[uuid.UUID, QueryLog] = {}
    if message_ids:
        logs = (
            await db.execute(
                select(QueryLog)
                .where(QueryLog.message_id.in_(message_ids))
                .order_by(QueryLog.created_at.desc())
            )
        ).scalars().all()
        for log in logs:
            if log.message_id is not None:
                log_by_message.setdefault(log.message_id, log)

    items: list[FeedbackAdminOut] = []
    for feedback in feedbacks:
        log = log_by_message.get(feedback.message_id)
        items.append(
            FeedbackAdminOut(
                id=feedback.id,
                rating=feedback.rating,
                comment=feedback.comment,
                created_at=feedback.created_at,
                user=UserBrief.model_validate(feedback.user) if feedback.user else None,
                question=log.question if log else None,
                answer_excerpt=(log.answer[:400] if log and log.answer else None),
            )
        )
    return items


# ── Оценка качества ───────────────────────────────────────────────────────────
@router.get("/evaluations/golden", response_model=list[GoldenQuestion])
async def golden_dataset(_: User = Depends(require_admin)) -> list[GoldenQuestion]:
    return [GoldenQuestion(**item) for item in load_golden_dataset()]


@router.get("/evaluations/runs", response_model=list[EvaluationRunOut])
async def list_evaluation_runs(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[EvaluationRunOut]:
    stmt = (
        select(EvaluationRun)
        .options(selectinload(EvaluationRun.creator))
        .order_by(EvaluationRun.created_at.desc())
        .limit(50)
    )
    runs = (await db.execute(stmt)).scalars().all()
    return [EvaluationRunOut.model_validate(run) for run in runs]


@router.post("/evaluations/runs", response_model=EvaluationRunOut, status_code=status.HTTP_201_CREATED)
async def start_evaluation_run(
    user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> EvaluationRunOut:
    running = (
        await db.execute(select(EvaluationRun.id).where(EvaluationRun.status == RunStatus.RUNNING.value).limit(1))
    ).scalar_one_or_none()
    if running is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Предыдущий прогон оценки ещё выполняется")
    dataset = load_golden_dataset()
    if not dataset:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Эталонный набор вопросов пуст")

    run = EvaluationRun(
        status=RunStatus.RUNNING.value,
        judge_model=settings.ollama_llm_model,
        total_items=len(dataset),
        completed_items=0,
        metrics={},
        created_by=user.id,
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)
    spawn(run_golden_evaluation(run.id, user.id))

    out = EvaluationRunOut.model_validate(run)
    out.creator = UserBrief.model_validate(user)
    return out


@router.get("/evaluations/runs/{run_id}", response_model=EvaluationRunDetail)
async def get_evaluation_run(
    run_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> EvaluationRunDetail:
    run = (
        await db.execute(
            select(EvaluationRun).options(selectinload(EvaluationRun.creator)).where(EvaluationRun.id == run_id)
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Прогон оценки не найден")
    evaluations = (
        await db.execute(
            select(Evaluation).where(Evaluation.run_id == run_id).order_by(Evaluation.created_at.asc())
        )
    ).scalars().all()
    base = EvaluationRunOut.model_validate(run)
    return EvaluationRunDetail(
        **base.model_dump(),
        evaluations=[EvaluationOut.model_validate(item) for item in evaluations],
    )


@router.post("/evaluations/answers/{query_id}", response_model=EvaluationOut)
async def evaluate_answer_from_log(
    query_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> EvaluationOut:
    log = await db.get(QueryLog, query_id)
    if log is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Запись журнала не найдена")
    try:
        evaluation = await evaluate_logged_query(db, log)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except OllamaError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return EvaluationOut.model_validate(evaluation)
