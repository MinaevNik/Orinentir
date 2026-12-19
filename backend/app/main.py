"""Точка входа FastAPI: API, статика SPA, lifespan, middleware."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.database import engine
from app.routers import admin, auth, chat, documents, meta, search, users
from app.services.evaluation import mark_interrupted_runs
from app.services.ingest import resume_pending_ingestions
from app.services.ollama import OllamaError
from app.services.tasks import shutdown_tasks

logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.upload_path.mkdir(parents=True, exist_ok=True)
    try:
        resumed = await resume_pending_ingestions()
        interrupted = await mark_interrupted_runs()
        if resumed or interrupted:
            logger.info("Восстановление после рестарта: индексаций=%s, прерванных оценок=%s", resumed, interrupted)
    except Exception:  # noqa: BLE001 — не блокируем старт, если БД ещё не готова (например, идут миграции)
        logger.exception("Не удалось восстановить фоновые задачи при старте приложения")
    yield
    await shutdown_tasks()
    await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Корпоративный ИИ-ассистент по базе знаний: загрузка PDF/DOCX/TXT, векторный и гибридный поиск "
        "(PostgreSQL + pgvector), RAG на локальных моделях Ollama, ссылки на первоисточники, "
        "разграничение доступа, MCP-сервер, журналирование запросов и оценка качества ответов."
    ),
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_tags=[
        {"name": "auth", "description": "Аутентификация и текущий пользователь"},
        {"name": "documents", "description": "Загрузка документов, ACL, чанки и оригиналы файлов"},
        {"name": "search", "description": "Семантический и гибридный поиск по базе знаний"},
        {"name": "chat", "description": "RAG-чат, диалоги и обратная связь"},
        {"name": "admin", "description": "Журнал запросов, статистика и оценка качества"},
        {"name": "users", "description": "Управление пользователями (администратор)"},
        {"name": "system", "description": "Метаданные и health-check"},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


@app.exception_handler(OllamaError)
async def ollama_error_handler(_: Request, exc: OllamaError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


app.include_router(auth.router)
app.include_router(meta.router)
app.include_router(documents.router)
app.include_router(search.router)
app.include_router(chat.router)
app.include_router(admin.router)
app.include_router(users.router)

# Статика собранного React-приложения (frontend/dist) и SPA-fallback.
_dist = settings.frontend_dist
_assets = _dist / "assets"
if _assets.is_dir():
    app.mount("/assets", StaticFiles(directory=str(_assets)), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path == "api":
        raise HTTPException(status_code=404, detail="Эндпоинт не найден")
    dist = _dist.resolve()
    if full_path:
        candidate = (dist / full_path).resolve()
        if candidate.is_file() and (candidate == dist or dist in candidate.parents):
            return FileResponse(candidate)
    index_file = dist / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return JSONResponse(
        {
            "message": "AI Knowledge Assistant API работает. Frontend ещё не собран.",
            "docs": "/docs",
            "hint": "Соберите интерфейс: cd frontend && npm install && npm run build",
        }
    )
