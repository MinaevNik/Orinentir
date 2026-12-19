"""Pydantic-схемы API (запросы, ответы, DTO)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

RoleLiteral = Literal["admin", "manager", "employee"]


# ── Пользователи и аутентификация ─────────────────────────────────────────────
class UserBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: str
    role: str
    department: str


class UserOut(UserBrief):
    is_active: bool
    created_at: datetime


class DemoAccount(BaseModel):
    role: str
    role_label: str
    email: str
    password: str
    full_name: str
    description: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=8, max_length=200)
    role: RoleLiteral = "employee"
    department: str = Field(min_length=1, max_length=64)
    is_active: bool = True


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    password: str | None = Field(default=None, min_length=8, max_length=200)
    role: RoleLiteral | None = None
    department: str | None = Field(default=None, min_length=1, max_length=64)
    is_active: bool | None = None


# ── Документы и ACL ───────────────────────────────────────────────────────────
class AclEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    subject_type: str
    subject_value: str


class AclUpdate(BaseModel):
    visibility: Literal["public", "restricted"]
    departments: list[str] = Field(default_factory=list)
    roles: list[RoleLiteral] = Field(default_factory=list)
    user_ids: list[uuid.UUID] = Field(default_factory=list)


class DocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    original_filename: str
    file_ext: str
    mime_type: str
    size_bytes: int
    description: str | None
    visibility: str
    owner_id: uuid.UUID
    owner_name: str
    status: str
    error_message: str | None
    page_count: int | None
    chunk_count: int
    embedding_model: str | None
    processed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    acl: list[AclEntryOut] = Field(default_factory=list)
    can_manage: bool = False


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    chunk_index: int
    page_number: int | None
    section_title: str | None
    content: str
    char_count: int


# ── Поиск ─────────────────────────────────────────────────────────────────────
class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    top_k: int = Field(default=8, ge=1, le=20)
    mode: Literal["hybrid", "semantic"] = "hybrid"
    document_ids: list[uuid.UUID] | None = None

    @field_validator("query")
    @classmethod
    def _strip_query(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Поисковый запрос слишком короткий")
        return value


class SearchResult(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    file_ext: str
    page_number: int | None
    section_title: str | None
    snippet: str
    score: float
    semantic_score: float
    keyword_score: float
    match_type: str


class SearchResponse(BaseModel):
    query: str
    mode: str
    results: list[SearchResult]
    total: int
    latency_ms: int
    query_id: uuid.UUID | None = None


# ── RAG-чат ───────────────────────────────────────────────────────────────────
class SourceOut(BaseModel):
    index: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    file_ext: str
    page_number: int | None
    section_title: str | None
    snippet: str
    score: float
    semantic_score: float
    keyword_score: float
    cited: bool = False


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    conversation_id: uuid.UUID | None = None
    top_k: int | None = Field(default=None, ge=1, le=10)

    @field_validator("question")
    @classmethod
    def _strip_question(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Вопрос слишком короткий")
        return value


class AskResponse(BaseModel):
    conversation_id: uuid.UUID
    message_id: uuid.UUID | None
    query_id: uuid.UUID | None
    answer: str
    sources: list[SourceOut] = Field(default_factory=list)
    model: str | None
    latency_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None
    status: str
    created_at: datetime


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    sources: list[SourceOut] = Field(default_factory=list)
    model: str | None = None
    query_log_id: uuid.UUID | None = None
    created_at: datetime
    feedback: int | None = None
    feedback_comment: str | None = None


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ConversationDetail(ConversationOut):
    messages: list[MessageOut] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    rating: Literal[1, -1]
    comment: str | None = Field(default=None, max_length=1000)

    @field_validator("comment")
    @classmethod
    def _clean_comment(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class FeedbackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    message_id: uuid.UUID
    rating: int
    comment: str | None
    created_at: datetime
    updated_at: datetime


# ── Журнал запросов ───────────────────────────────────────────────────────────
class QueryLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user: UserBrief | None = None
    conversation_id: uuid.UUID | None
    message_id: uuid.UUID | None
    kind: str
    client: str
    question: str
    answer: str | None
    model: str | None
    sources: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None
    top_score: float | None
    status: str
    error: str | None
    created_at: datetime


class QueryLogPage(BaseModel):
    items: list[QueryLogOut]
    total: int
    limit: int
    offset: int


class FeedbackAdminOut(BaseModel):
    id: uuid.UUID
    rating: int
    comment: str | None
    created_at: datetime
    user: UserBrief | None
    question: str | None
    answer_excerpt: str | None


# ── Оценка качества ───────────────────────────────────────────────────────────
class EvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID | None
    query_log_id: uuid.UUID | None
    question: str
    expected_answer: str | None
    answer: str
    sources: list[dict[str, Any]] = Field(default_factory=list)
    scores: dict[str, Any] = Field(default_factory=dict)
    rationale: str | None
    retrieval_hit: bool | None
    judge_model: str
    latency_ms: int
    created_at: datetime


class EvaluationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    judge_model: str
    total_items: int
    completed_items: int
    metrics: dict[str, Any] = Field(default_factory=dict)
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    creator: UserBrief | None = None


class EvaluationRunDetail(EvaluationRunOut):
    evaluations: list[EvaluationOut] = Field(default_factory=list)


class GoldenQuestion(BaseModel):
    id: str
    question: str
    expected_answer: str
    expected_document: str
    category: str


class OverviewOut(BaseModel):
    documents_total: int
    documents_ready: int
    documents_processing: int
    documents_failed: int
    chunks_total: int
    users_total: int
    users_active: int
    queries_total: int
    rag_queries: int
    search_queries: int
    error_queries: int
    no_context_queries: int
    avg_latency_ms: float | None
    feedback_up: int
    feedback_down: int
    satisfaction_rate: float | None
    evaluations_count: int
    avg_groundedness: float | None
    avg_relevance: float | None
    avg_completeness: float | None
    avg_citation_quality: float | None
    avg_overall: float | None
    retrieval_hit_rate: float | None
    runs_count: int
    last_run_at: datetime | None


# ── Системные ─────────────────────────────────────────────────────────────────
class DepartmentOut(BaseModel):
    code: str
    label: str


class MetaOut(BaseModel):
    app_name: str
    version: str
    demo_mode: bool
    demo_accounts: list[DemoAccount] = Field(default_factory=list)
    departments: list[DepartmentOut]
    roles: dict[str, str]
    max_upload_mb: int
    embedding_dim: int
    rag_top_k: int
    llm_model: str
    embed_model: str


class OllamaModelHealth(BaseModel):
    configured: str
    available: bool


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: bool
    ollama: bool
    llm_model: OllamaModelHealth
    embed_model: OllamaModelHealth
    detail: str | None = None
