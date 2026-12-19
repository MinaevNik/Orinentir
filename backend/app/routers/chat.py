"""RAG-чат: вопросы, диалоги, история сообщений и обратная связь пользователей."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models import ChatMessage, Conversation, Feedback, User
from app.routers.common import get_client_name
from app.schemas import (
    AskRequest,
    AskResponse,
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
    FeedbackOut,
    FeedbackRequest,
    MessageOut,
    SourceOut,
)
from app.services.ollama import OllamaError
from app.services.rag import answer_question

router = APIRouter(prefix="/api/chat", tags=["chat"])


async def _get_owned_conversation(db: AsyncSession, conversation_id: uuid.UUID, user: User) -> Conversation:
    conversation = await db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Диалог не найден")
    return conversation


@router.post("/ask", response_model=AskResponse)
async def ask(
    payload: AskRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AskResponse:
    try:
        result = await answer_question(
            db,
            user,
            payload.question,
            conversation_id=payload.conversation_id,
            top_k=payload.top_k,
            client=get_client_name(request),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except OllamaError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return AskResponse(**result)


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ConversationOut]:
    stmt = (
        select(Conversation, func.count(ChatMessage.id).label("message_count"))
        .outerjoin(ChatMessage, ChatMessage.conversation_id == Conversation.id)
        .where(Conversation.user_id == user.id)
        .group_by(Conversation.id)
        .order_by(Conversation.updated_at.desc())
        .limit(100)
    )
    rows = (await db.execute(stmt)).all()
    return [
        ConversationOut(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            message_count=int(message_count),
        )
        for conversation, message_count in rows
    ]


@router.post("/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    payload: ConversationCreate | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationOut:
    title = (payload.title.strip() if payload and payload.title else "") or "Новый диалог"
    conversation = Conversation(user_id=user.id, title=title[:200])
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return ConversationOut(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        message_count=0,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationDetail:
    conversation = await _get_owned_conversation(db, conversation_id, user)
    messages = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation.id)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        )
    ).scalars().all()

    feedback_map: dict[uuid.UUID, Feedback] = {}
    if messages:
        message_ids = [message.id for message in messages]
        feedbacks = (
            await db.execute(
                select(Feedback).where(Feedback.user_id == user.id, Feedback.message_id.in_(message_ids))
            )
        ).scalars().all()
        feedback_map = {feedback.message_id: feedback for feedback in feedbacks}

    message_out: list[MessageOut] = []
    for message in messages:
        feedback = feedback_map.get(message.id)
        message_out.append(
            MessageOut(
                id=message.id,
                role=message.role,
                content=message.content,
                sources=[SourceOut.model_validate(source) for source in (message.sources or [])],
                model=message.model,
                query_log_id=message.query_log_id,
                created_at=message.created_at,
                feedback=feedback.rating if feedback else None,
                feedback_comment=feedback.comment if feedback else None,
            )
        )
    return ConversationDetail(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        message_count=len(message_out),
        messages=message_out,
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
async def rename_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationOut:
    conversation = await _get_owned_conversation(db, conversation_id, user)
    conversation.title = payload.title.strip()[:200]
    await db.commit()
    await db.refresh(conversation)
    count = (
        await db.execute(select(func.count(ChatMessage.id)).where(ChatMessage.conversation_id == conversation.id))
    ).scalar_one()
    return ConversationOut(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        message_count=int(count),
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    conversation = await _get_owned_conversation(db, conversation_id, user)
    await db.delete(conversation)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/messages/{message_id}/feedback", response_model=FeedbackOut)
async def set_feedback(
    message_id: uuid.UUID,
    payload: FeedbackRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Feedback:
    message = (
        await db.execute(
            select(ChatMessage)
            .join(Conversation, Conversation.id == ChatMessage.conversation_id)
            .where(
                ChatMessage.id == message_id,
                ChatMessage.role == "assistant",
                Conversation.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if message is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Сообщение не найдено")

    feedback = (
        await db.execute(select(Feedback).where(Feedback.message_id == message_id, Feedback.user_id == user.id))
    ).scalar_one_or_none()
    if feedback is None:
        feedback = Feedback(
            message_id=message_id,
            user_id=user.id,
            rating=payload.rating,
            comment=payload.comment,
        )
        db.add(feedback)
    else:
        feedback.rating = payload.rating
        feedback.comment = payload.comment
    await db.commit()
    await db.refresh(feedback)
    return feedback
