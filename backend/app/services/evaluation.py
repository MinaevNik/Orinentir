"""Оценка качества ответов: LLM-as-a-judge (Ollama) и прогон по эталонному набору вопросов."""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import SessionLocal
from app.domain import QueryKind, QueryStatus, RunStatus
from app.models import Evaluation, EvaluationRun, QueryLog, User
from app.services.ollama import ChatResult, OllamaClient, get_ollama
from app.services.rag import answer_question

logger = logging.getLogger(__name__)
settings = get_settings()

CRITERIA = ("groundedness", "relevance", "completeness", "citation_quality")

JUDGE_SYSTEM_PROMPT = """Ты — строгий эксперт по оценке качества ответов RAG-систем (Retrieval-Augmented Generation). Оценивай ответ объективно и не будь снисходительным.

Критерии (целое число от 1 до 5):
- groundedness: подтверждаются ли все факты в ответе предоставленным контекстом. 5 — каждое утверждение подтверждено контекстом; 1 — галлюцинации или противоречие контексту.
- relevance: отвечает ли ответ на заданный вопрос по существу. 5 — прямо и точно отвечает; 1 — не отвечает на вопрос.
- completeness: насколько полно раскрыт ответ. Сравни с эталонным ответом (если он дан) и с контекстом. 5 — полный и достаточный ответ; 1 — почти ничего полезного.
- citation_quality: корректность и достаточность ссылок [n] на фрагменты контекста. 5 — ссылки точные, существенные утверждения подкреплены; 1 — ссылок нет или они не соответствуют контексту.

Правила:
- Если в ответе нет ссылок [n], citation_quality не может быть выше 2.
- Если ответ содержит факты, которых нет в контексте, groundedness не может быть выше 2.
- Если ассистент отказался отвечать, хотя в контексте есть ответ, relevance и completeness не могут быть выше 2.
- Эталонный ответ используй только для проверки полноты, не требуй дословного совпадения.
- rationale — 1–2 предложения на русском языке с обоснованием оценок.

Верни ТОЛЬКО валидный JSON-объект без Markdown и комментариев:
{"groundedness": 1, "relevance": 1, "completeness": 1, "citation_quality": 1, "rationale": "..."}"""


def load_golden_dataset() -> list[dict[str, Any]]:
    data = json.loads(Path(settings.golden_dataset_path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Эталонный набор вопросов должен быть списком")
    return data


def extract_json_object(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise ValueError("В ответе модели не найден JSON-объект") from None
        data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("Ожидался JSON-объект")
    return data


def _clamp_criterion(value: Any) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        raise ValueError(f"Некорректная оценка критерия: {value!r}") from None
    return max(1, min(5, number))


def _normalize_title(value: str) -> str:
    value = value.lower().replace("ё", "е")
    value = re.sub(r"[^\w\s]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def check_retrieval_hit(expected_document: str | None, sources: list[dict[str, Any]]) -> bool | None:
    if not expected_document:
        return None
    expected = _normalize_title(expected_document)
    for source in sources:
        title = _normalize_title(str(source.get("document_title", "")))
        if title and (expected in title or title in expected):
            return True
    return False


def _format_sources_for_judge(sources: list[dict[str, Any]], limit: int = 12_000) -> str:
    blocks: list[str] = []
    total = 0
    for position, source in enumerate(sources, start=1):
        index = source.get("index", position)
        header_parts = [f"[{index}] Документ: «{source.get('document_title', 'Без названия')}»"]
        if source.get("section_title"):
            header_parts.append(f"Раздел: «{source['section_title']}»")
        if source.get("page_number"):
            header_parts.append(f"Страница: {source['page_number']}")
        block = " | ".join(header_parts) + "\n" + str(source.get("snippet", ""))
        if blocks and total + len(block) > limit:
            break
        blocks.append(block)
        total += len(block)
    return "\n\n---\n\n".join(blocks) if blocks else "(контекст не был передан ассистенту)"


async def judge_answer(
    ollama: OllamaClient,
    *,
    question: str,
    answer: str,
    sources: list[dict[str, Any]],
    expected_answer: str | None = None,
) -> tuple[dict[str, Any], str, int]:
    """Оценивает ответ по четырём критериям. Возвращает (scores, rationale, judge_latency_ms)."""
    started = time.perf_counter()
    context_text = _format_sources_for_judge(sources)
    reference = expected_answer or "не задан"
    user_prompt = (
        f"ВОПРОС СОТРУДНИКА:\n{question}\n\n"
        f"КОНТЕКСТ, ПЕРЕДАННЫЙ АССИСТЕНТУ:\n{context_text}\n\n"
        f"ЭТАЛОННЫЙ ОТВЕТ (для проверки полноты):\n{reference}\n\n"
        f"ОТВЕТ АССИСТЕНТА:\n{answer}\n\n"
        "Оцени ответ строго по четырём критериям и верни только JSON."
    )
    messages = [
        {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    last_error: Exception | None = None
    raw = ""
    for attempt in range(2):
        try:
            result: ChatResult = await ollama.chat(
                messages, temperature=0.0, num_predict=450, response_format="json"
            )
            raw = result.content
            data = extract_json_object(raw)
            scores: dict[str, Any] = {criterion: _clamp_criterion(data.get(criterion)) for criterion in CRITERIA}
            rationale = str(data.get("rationale") or "").strip() or "Обоснование не указано."
            scores["overall"] = round(sum(scores[c] for c in CRITERIA) / len(CRITERIA), 2)
            return scores, rationale[:2000], int((time.perf_counter() - started) * 1000)
        except Exception as exc:  # noqa: BLE001 — пробуем ещё раз с уточнением
            last_error = exc
            logger.warning("Попытка %s оценки ответа судьёй не удалась: %s", attempt + 1, exc)
            messages = [
                *messages,
                {"role": "assistant", "content": raw[:2000] or "{}"},
                {
                    "role": "user",
                    "content": (
                        "Ответ не принят. Верни строго один JSON-объект вида "
                        '{"groundedness": 1-5, "relevance": 1-5, "completeness": 1-5, '
                        '"citation_quality": 1-5, "rationale": "..."} без пояснений.'
                    ),
                },
            ]
    raise ValueError(f"Не удалось получить оценку судьи: {last_error}")


def _empty_scores() -> dict[str, Any]:
    return {criterion: 0 for criterion in CRITERIA} | {"overall": 0.0}


def _aggregate(
    score_rows: list[dict[str, Any]],
    hit_rows: list[bool | None],
    latencies: list[int],
) -> dict[str, Any]:
    def avg(key: str) -> float | None:
        values = [float(row[key]) for row in score_rows if row.get(key) is not None]
        return round(sum(values) / len(values), 2) if values else None

    hits = [hit for hit in hit_rows if hit is not None]
    return {
        "avg_groundedness": avg("groundedness"),
        "avg_relevance": avg("relevance"),
        "avg_completeness": avg("completeness"),
        "avg_citation_quality": avg("citation_quality"),
        "avg_overall": avg("overall"),
        "retrieval_hit_rate": round(sum(1 for hit in hits if hit) / len(hits), 3) if hits else None,
        "avg_latency_ms": int(sum(latencies) / len(latencies)) if latencies else None,
    }


async def run_golden_evaluation(run_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Фоновая задача: прогоняет эталонный набор вопросов и сохраняет оценки."""
    dataset = load_golden_dataset()
    ollama = get_ollama()
    score_rows: list[dict[str, Any]] = []
    hit_rows: list[bool | None] = []
    latencies: list[int] = []
    errors: list[str] = []

    try:
        async with SessionLocal() as db:
            run = await db.get(EvaluationRun, run_id)
            if run is None:
                return
            run.total_items = len(dataset)
            await db.commit()

        for index, item in enumerate(dataset):
            started = time.perf_counter()
            item_error: str | None = None
            answer_text = ""
            sources: list[dict[str, Any]] = []
            retrieval_hit: bool | None = None
            scores = _empty_scores()
            rationale = ""

            try:
                async with SessionLocal() as db:
                    user = await db.get(User, user_id)
                    if user is None or not user.is_active:
                        raise RuntimeError("Пользователь для запуска оценки не найден или отключён")
                    result = await answer_question(
                        db,
                        user,
                        item["question"],
                        persist=False,
                        log=False,
                        client="evaluation",
                        ollama=ollama,
                    )
                answer_text = result["answer"]
                sources = result["sources"]
                retrieval_hit = check_retrieval_hit(item.get("expected_document"), sources)
                scores, rationale, _ = await judge_answer(
                    ollama,
                    question=item["question"],
                    answer=answer_text,
                    sources=sources,
                    expected_answer=item.get("expected_answer"),
                )
            except Exception as exc:  # noqa: BLE001 — ошибка одного вопроса не должна ронять весь прогон
                item_error = str(exc) or exc.__class__.__name__
                logger.exception("Ошибка оценки вопроса %s", item.get("id"))
                errors.append(f"{item.get('id', index)}: {item_error}")
                rationale = f"Ошибка при оценке: {item_error[:400]}"

            latency_ms = int((time.perf_counter() - started) * 1000)
            if item_error:
                scores = _empty_scores()
            score_rows.append(scores)
            hit_rows.append(retrieval_hit)
            latencies.append(latency_ms)

            async with SessionLocal() as db:
                run = await db.get(EvaluationRun, run_id)
                if run is None:
                    return
                db.add(
                    Evaluation(
                        run_id=run_id,
                        question=item["question"],
                        expected_answer=item.get("expected_answer"),
                        answer=answer_text,
                        sources=sources,
                        scores=scores,
                        rationale=rationale,
                        retrieval_hit=retrieval_hit,
                        judge_model=ollama.llm_model,
                        latency_ms=latency_ms,
                    )
                )
                run.completed_items = index + 1
                await db.commit()

        metrics = _aggregate(score_rows, hit_rows, latencies)
        metrics["errors"] = len(errors)
        metrics["total"] = len(dataset)
        async with SessionLocal() as db:
            run = await db.get(EvaluationRun, run_id)
            if run is None:
                return
            run.metrics = metrics
            run.finished_at = datetime.now(UTC)
            if errors and len(errors) >= len(dataset):
                run.status = RunStatus.FAILED.value
                run.error = errors[0][:1000]
            else:
                run.status = RunStatus.COMPLETED.value
                run.error = errors[0][:1000] if errors else None
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.exception("Прогон оценки %s завершился с ошибкой", run_id)
        async with SessionLocal() as db:
            run = await db.get(EvaluationRun, run_id)
            if run is not None:
                run.status = RunStatus.FAILED.value
                run.error = (str(exc) or exc.__class__.__name__)[:1000]
                run.finished_at = datetime.now(UTC)
                await db.commit()


async def evaluate_logged_query(
    db: AsyncSession, log: QueryLog, ollama: OllamaClient | None = None
) -> Evaluation:
    """Оценивает конкретный RAG-ответ из журнала запросов (без эталона)."""
    if log.kind != QueryKind.RAG.value:
        raise ValueError("Оценивать можно только ответы RAG-чата")
    if log.status == QueryStatus.ERROR.value or not log.answer:
        raise ValueError("У этого запроса нет ответа для оценки")
    ollama = ollama or get_ollama()
    started = time.perf_counter()
    scores, rationale, _ = await judge_answer(
        ollama,
        question=log.question,
        answer=log.answer,
        sources=log.sources or [],
        expected_answer=None,
    )
    latency_ms = int((time.perf_counter() - started) * 1000)
    evaluation = Evaluation(
        query_log_id=log.id,
        question=log.question,
        expected_answer=None,
        answer=log.answer,
        sources=log.sources or [],
        scores=scores,
        rationale=rationale,
        retrieval_hit=None,
        judge_model=ollama.llm_model,
        latency_ms=latency_ms,
    )
    db.add(evaluation)
    await db.commit()
    await db.refresh(evaluation)
    return evaluation


async def mark_interrupted_runs() -> int:
    """Помечает прогоны, прерванные рестартом приложения."""
    async with SessionLocal() as db:
        result = await db.execute(
            update(EvaluationRun)
            .where(EvaluationRun.status == RunStatus.RUNNING.value)
            .values(
                status=RunStatus.FAILED.value,
                error="Прогон был прерван перезапуском приложения. Запустите оценку заново.",
                finished_at=datetime.now(UTC),
            )
        )
        await db.commit()
        return int(result.rowcount or 0)
