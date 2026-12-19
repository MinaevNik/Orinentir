"""Юнит-тесты оценки качества: эталонный набор, парсинг JSON судьи, метрики."""

from __future__ import annotations

from typing import Any

import pytest

from app.services import evaluation
from app.services.evaluation import (
    CRITERIA,
    _aggregate,
    _clamp_criterion,
    check_retrieval_hit,
    extract_json_object,
    judge_answer,
    load_golden_dataset,
)
from app.services.ollama import ChatResult


def test_golden_dataset_has_expected_structure() -> None:
    dataset = load_golden_dataset()
    assert len(dataset) == 8
    assert [item["id"] for item in dataset] == [f"q{i:02d}" for i in range(1, 9)]
    for item in dataset:
        assert item["question"] and item["expected_answer"] and item["expected_document"]
        assert item["category"]
    documents = {item["expected_document"] for item in dataset}
    assert "Внутренний регламент: отпуска и отсутствия" in documents
    assert "Бюджетный регламент 2026: закупки и командировки" in documents


def test_extract_json_object_variants() -> None:
    assert extract_json_object('{"groundedness": 5}') == {"groundedness": 5}
    assert extract_json_object('```json\n{"groundedness": 4}\n```') == {"groundedness": 4}
    assert extract_json_object('Вот оценка: {"a": 1} — готово') == {"a": 1}
    with pytest.raises(ValueError):
        extract_json_object("без json")
    with pytest.raises(ValueError):
        extract_json_object("[1, 2, 3]")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(1, 1), (0, 1), (-5, 1), (5, 5), (6, 5), ("4", 4), (3.6, 4), (2.4, 2)],
)
def test_clamp_criterion(raw: Any, expected: int) -> None:
    assert _clamp_criterion(raw) == expected


@pytest.mark.parametrize("raw", [None, "abc", {}])
def test_clamp_criterion_rejects_invalid(raw: Any) -> None:
    with pytest.raises(ValueError):
        _clamp_criterion(raw)


def test_check_retrieval_hit_normalizes_titles() -> None:
    sources = [
        {"document_title": "Положение об оплате труда и премировании"},
        {"document_title": "Политика информационной безопасности"},
    ]
    # Регистр, «ё» и пунктуация не важны.
    assert check_retrieval_hit("политика информационной безопасности", sources) is True
    assert check_retrieval_hit("Положение об оплате труда и премировании", sources) is True
    assert check_retrieval_hit("Бюджетный регламент 2026: закупки и командировки", sources) is False
    assert check_retrieval_hit(None, sources) is None
    assert check_retrieval_hit("Политика", []) is False


def test_aggregate_metrics() -> None:
    score_rows = [
        {"groundedness": 5, "relevance": 5, "completeness": 4, "citation_quality": 5, "overall": 4.75},
        {"groundedness": 3, "relevance": 4, "completeness": 3, "citation_quality": 2, "overall": 3.0},
    ]
    metrics = _aggregate(score_rows, [True, False, None], [1200, 1800, 1500])
    assert metrics["avg_groundedness"] == 4.0
    assert metrics["avg_relevance"] == 4.5
    assert metrics["avg_completeness"] == 3.5
    assert metrics["avg_citation_quality"] == 3.5
    assert metrics["avg_overall"] == 3.88  # 3.875 → 3.88
    assert metrics["retrieval_hit_rate"] == 0.5
    assert metrics["avg_latency_ms"] == 1500

    empty = _aggregate([], [], [])
    assert empty["avg_overall"] is None
    assert empty["retrieval_hit_rate"] is None
    assert empty["avg_latency_ms"] is None


class FakeJudge:
    llm_model = "fake-judge"

    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def chat(self, messages: list[dict[str, str]], **kwargs: Any) -> ChatResult:
        self.calls.append({"messages": messages, **kwargs})
        return ChatResult(
            content=self.responses.pop(0),
            prompt_tokens=10,
            completion_tokens=10,
            total_ms=5,
            model=self.llm_model,
        )


@pytest.mark.asyncio
async def test_judge_answer_retries_and_clamps_scores() -> None:
    judge = FakeJudge(
        [
            "Извините, не могу вернуть JSON",  # первая попытка отклонена
            '```json\n{"groundedness": 6, "relevance": 0, "completeness": 4, "citation_quality": 3.6, '
            '"rationale": "Ответ полный, но ссылки частичные."}\n```',
        ]
    )
    scores, rationale, latency = await judge_answer(
        judge,  # type: ignore[arg-type]
        question="Сколько дней отпуска?",
        answer="28 дней [1].",
        sources=[{"index": 1, "document_title": "Регламент отпусков", "snippet": "Отпуск 28 дней"}],
        expected_answer="28 календарных дней.",
    )

    assert len(judge.calls) == 2
    assert judge.calls[0]["response_format"] == "json"
    assert set(scores) == set(CRITERIA) | {"overall"}
    assert scores == {
        "groundedness": 5,
        "relevance": 1,
        "completeness": 4,
        "citation_quality": 4,
        "overall": 3.5,
    }
    assert rationale == "Ответ полный, но ссылки частичные."
    assert isinstance(latency, int) and latency >= 0

    # Во второй попытке судье напоминают формат JSON и показывают прошлый ответ.
    second_messages = judge.calls[1]["messages"]
    assert any("Верни строго один JSON-объект" in m["content"] for m in second_messages)
    prompt = judge.calls[0]["messages"][1]["content"]
    assert "ВОПРОС СОТРУДНИКА:\nСколько дней отпуска?" in prompt
    assert "28 календарных дней." in prompt
    assert "Регламент отпусков" in prompt


@pytest.mark.asyncio
async def test_judge_answer_fails_after_two_invalid_attempts() -> None:
    judge = FakeJudge(["не json", "снова не json"])
    with pytest.raises(ValueError):
        await judge_answer(
            judge,  # type: ignore[arg-type]
            question="Вопрос",
            answer="Ответ",
            sources=[],
        )
    assert len(judge.calls) == 2


def test_format_sources_for_judge_handles_empty() -> None:
    assert evaluation._format_sources_for_judge([]) == "(контекст не был передан ассистенту)"
