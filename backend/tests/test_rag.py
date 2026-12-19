"""Юнит-тесты RAG-пайплайна: цитаты, контекст, порог релевантности, сценарии ответа с fake Ollama."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.models import User
from app.services import rag
from app.services.ollama import ChatResult
from app.services.retrieval import RetrievedChunk


def _chunk(
    *,
    content: str = "Ежегодный основной оплачиваемый отпуск составляет 28 календарных дней.",
    document_title: str = "Внутренний регламент: отпуска и отсутствия",
    semantic_score: float = 0.7,
    keyword_score: float = 0.0,
    page_number: int | None = 1,
    section_title: str | None = "Отпуска",
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        document_title=document_title,
        file_ext=".txt",
        page_number=page_number,
        section_title=section_title,
        content=content,
        semantic_score=semantic_score,
        keyword_score=keyword_score,
        score=0.5,
        match_type="hybrid",
    )


class FakeOllama:
    def __init__(self, answer: str = "Ответ [1].") -> None:
        self.answer = answer
        self.llm_model = "fake-llm:latest"
        self.embed_model = "fake-embed"
        self.chat_calls: list[dict[str, Any]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0, 0.0] for _ in texts]

    async def embed_one(self, text: str) -> list[float]:
        return [0.0, 0.0]

    async def chat(self, messages: list[dict[str, str]], **kwargs: Any) -> ChatResult:
        self.chat_calls.append({"messages": messages, **kwargs})
        return ChatResult(
            content=self.answer,
            prompt_tokens=100,
            completion_tokens=20,
            total_ms=10,
            model=self.llm_model,
        )


def _user() -> User:
    return User(
        id=uuid.uuid4(),
        email="employee@company.ru",
        full_name="Мария Орлова",
        password_hash="x",
        role="employee",
        department="sales",
        is_active=True,
    )


def test_parse_and_sanitize_citations_keeps_only_valid_sources() -> None:
    answer = "Отпуск — 28 дней [1]. Больничный — 3 дня [2]. Выдумка [9]."
    cleaned, cited = rag.parse_and_sanitize_citations(answer, source_count=2)
    assert cleaned == "Отпуск — 28 дней [1]. Больничный — 3 дня [2]. Выдумка."
    assert cited == [1, 2]


def test_parse_and_sanitize_citations_normalizes_groups_and_duplicates() -> None:
    cleaned, cited = rag.parse_and_sanitize_citations("Факт [1, 1, 3] и еще [2, 7].", source_count=3)
    assert cleaned == "Факт [1, 3] и еще [2]."
    assert cited == [1, 2, 3]


def test_parse_and_sanitize_citations_cleans_punctuation() -> None:
    cleaned, cited = rag.parse_and_sanitize_citations("Только внешняя ссылка [5].", source_count=2)
    assert cleaned == "Только внешняя ссылка."
    assert cited == []


def test_context_blocks_number_sources_from_one() -> None:
    chunks = [
        _chunk(page_number=1, section_title="Отпуска"),
        _chunk(page_number=2, section_title=None, document_title="Политика ИБ", content="Текст про пароли."),
    ]
    context, included = rag._context_blocks(chunks)
    assert len(included) == 2
    assert context.startswith("[1] Документ: «Внутренний регламент: отпуска и отсутствия» | Раздел: «Отпуска» | Страница: 1")
    assert "[2] Документ: «Политика ИБ» | Страница: 2" in context
    assert "\n\n---\n\n" in context


def test_context_blocks_respects_max_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rag.settings, "max_context_chars", 150)
    chunks = [_chunk(content="Первый фрагмент. " * 5), _chunk(content="Второй фрагмент." * 5)]
    context, included = rag._context_blocks(chunks)
    assert len(included) == 1
    assert "[1]" in context and "[2]" not in context


@pytest.mark.parametrize(
    ("semantic", "keyword", "expected"),
    [
        (0.56, 0.0, True),  # смысловое сходство на пороге
        (0.70, 0.0, True),
        (0.30, 0.0, False),
        (0.55, 0.60, True),  # fallback: ключевые слова + почти пороговое сходство
        (0.54, 0.55, True),
        (0.53, 0.90, False),
        (0.55, 0.54, False),
        (0.20, 0.95, False),
    ],
)
def test_has_relevant_context_gate(semantic: float, keyword: float, expected: bool) -> None:
    chunks = [_chunk(semantic_score=semantic, keyword_score=keyword)]
    assert rag._has_relevant_context(chunks) is expected


def test_has_relevant_context_empty_and_best_of_many() -> None:
    assert rag._has_relevant_context([]) is False
    chunks = [
        _chunk(semantic_score=0.40, keyword_score=0.10),
        _chunk(semantic_score=0.62, keyword_score=0.20),
        _chunk(semantic_score=0.30, keyword_score=0.30),
    ]
    assert rag._has_relevant_context(chunks) is True


@pytest.mark.asyncio
async def test_answer_question_returns_no_context_without_llm_call(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeOllama()

    async def fake_search_chunks(*args: Any, **kwargs: Any) -> list[RetrievedChunk]:
        return [_chunk(semantic_score=0.2, keyword_score=0.1)]

    monkeypatch.setattr(rag, "search_chunks", fake_search_chunks)
    result = await rag.answer_question(
        None,  # type: ignore[arg-type] — при persist=False и log=False БД не используется
        _user(),
        "Как приготовить борщ?",
        persist=False,
        log=False,
        ollama=fake,  # type: ignore[arg-type]
    )

    assert result["status"] == "no_context"
    assert result["answer"] == rag.NO_CONTEXT_ANSWER
    assert result["sources"] == []
    assert result["model"] is None
    assert fake.chat_calls == []
    assert result["message_id"] is None and result["query_id"] is None


@pytest.mark.asyncio
async def test_answer_question_success_sanitizes_citations_and_marks_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeOllama(answer="Отпуск составляет 28 календарных дней [1]. Лишняя ссылка [7].")
    chunk = _chunk(semantic_score=0.72)

    async def fake_search_chunks(*args: Any, **kwargs: Any) -> list[RetrievedChunk]:
        return [chunk]

    monkeypatch.setattr(rag, "search_chunks", fake_search_chunks)
    result = await rag.answer_question(
        None,  # type: ignore[arg-type]
        _user(),
        "Сколько дней длится ежегодный отпуск?",
        persist=False,
        log=False,
        ollama=fake,  # type: ignore[arg-type]
    )

    assert result["status"] == "success"
    assert result["answer"] == "Отпуск составляет 28 календарных дней [1]. Лишняя ссылка."
    assert result["model"] == "fake-llm:latest"
    assert result["prompt_tokens"] == 100 and result["completion_tokens"] == 20
    assert len(result["sources"]) == 1
    source = result["sources"][0]
    assert source["index"] == 1
    assert source["document_title"] == "Внутренний регламент: отпуска и отсутствия"
    assert source["cited"] is True
    assert source["chunk_id"] == str(chunk.chunk_id)
    assert len(fake.chat_calls) == 1

    # В промпт попадает контекст с нумерованным фрагментом и правилами цитирования.
    messages = fake.chat_calls[0]["messages"]
    assert messages[0]["role"] == "system"
    assert "Опирайся ИСКЛЮЧИТЕЛЬНО на сведения" in messages[0]["content"]
    assert "Вопрос сотрудника:" in messages[-1]["content"]
    assert "[1] Документ: «Внутренний регламент: отпуска и отсутствия»" in messages[-1]["content"]


@pytest.mark.asyncio
async def test_answer_question_marks_uncited_source(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeOllama(answer="Ответ без ссылок на источники.")

    async def fake_search_chunks(*args: Any, **kwargs: Any) -> list[RetrievedChunk]:
        return [_chunk(semantic_score=0.65)]

    monkeypatch.setattr(rag, "search_chunks", fake_search_chunks)
    result = await rag.answer_question(
        None,  # type: ignore[arg-type]
        _user(),
        "Сколько дней отпуска?",
        persist=False,
        log=False,
        ollama=fake,  # type: ignore[arg-type]
    )

    assert result["status"] == "success"
    assert result["sources"][0]["cited"] is False
