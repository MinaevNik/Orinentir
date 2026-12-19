# Ориентир — корпоративный ИИ-ассистент по базе знаний

Полнофункциональный локальный ассистент, который отвечает сотрудникам на вопросы по внутренним документам компании: загружает PDF/DOCX/TXT, строит векторный индекс в PostgreSQL + pgvector, ищет гибридно (вектор + полнотекстовый поиск), генерирует ответы со ссылками на первоисточники через локальные модели Ollama, соблюдает разграничение доступа (ACL), журналирует запросы, оценивает качество ответов (LLM-судья) и предоставляет собственный MCP-сервер для подключения к ИИ-клиентам.

> Всё работает локально: документы, эмбеддинги и генерация не покидают контур компании. Внешние API не используются.

**Навигация:** [Возможности](#возможности) · [Скриншоты](#скриншоты) · [Быстрый старт](#быстрый-старт-windows-без-docker) · [Docker Compose](#docker-compose) · [Демо-аккаунты и пароли](#демо-данные) · [REST API](#rest-api) · [MCP-сервер](#mcp-сервер) · [Тесты](#тесты-и-проверки)

---

## Возможности

| Блок | Что реализовано |
|---|---|
| Документы | Загрузка `.pdf`, `.docx`, `.txt` (до 25 МБ), проверка расширения/сигнатуры/дублей по SHA-256, извлечение текста по страницам/разделам/таблицам, разбиение на пересекающиеся чанки, фоновая индексация и переиндексация, скачивание оригинала |
| Векторизация | Эмбеддинги `bge-m3` (1024 измерения) через Ollama, хранение в `pgvector`, HNSW-индекс (`vector_cosine_ops`) |
| Поиск | Семантический (`semantic`) и гибридный (`hybrid`): kNN по косинусному сходству + полнотекстовый поиск PostgreSQL (`russian`, OR-семантика) со слиянием через взвешенный Reciprocal Rank Fusion (K=60); ACL применяется в SQL до ранжирования |
| RAG-чат | Ответы локальной моделью `qwen3.5:9b-q4_K_M` (Ollama), системный промпт с запретом галлюцинаций и защитой от prompt injection, цитаты `[n]` с проверкой и очисткой несуществующих ссылок, порог релевантности контекста (`RAG_MIN_SIMILARITY`), честный ответ «нет данных» (`no_context`), история диалогов, обратная связь 👍/👎 с комментарием |
| Доступ (ACL) | Публичные и ограниченные документы; ограниченный доступ выдаётся отделу, роли или конкретному пользователю; владелец документа и администратор управляют ACL, переиндексацией и удалением; проверка прав в SQL-запросах поиска и списков |
| Пользователи | JWT-аутентификация (Argon2-хеши паролей), роли `admin` / `manager` / `employee`, отделы, CRUD пользователей администратором, блокировка отключённых пользователей |
| Журнал запросов | Логирование всех RAG- и поисковых запросов (пользователь, клиент `web`/`mcp`/`api`, вопрос, ответ, источники, модель, токены, задержка, статус, ошибка), фильтры, пагинация, экспорт CSV (с BOM для Excel) |
| Оценка качества | Эталонный набор из 8 вопросов с ожидаемыми ответами и документами; прогон в фоне с оценкой LLM-судьёй по критериям groundedness, relevance, completeness, citation_quality (1–5), overall и retrieval_hit; оценка отдельного ответа из журнала; метрики и дашборд |
| MCP | Собственный MCP-сервер (`search_knowledge_base`, `ask_knowledge_base`, `list_available_documents`), транспорт stdio и streamable-http, работа от имени сервисного пользователя через REST API (ACL и журналирование применяются автоматически) |
| Интерфейс | React 19 + Vite 7 + TypeScript (светлая редакционная тема «Ориентир», локальные шрифты `Inter` / `Source Serif 4` / `JetBrains Mono` через `@fontsource`, анимации `motion` с учётом `prefers-reduced-motion`, скелетоны загрузки): вход, чат с источниками и историей, поиск, документы, качество, журнал, пользователи; раздаётся FastAPI из `frontend/dist` |
| Развёртывание | Локальные PowerShell-скрипты (PostgreSQL на `55432`, Ollama, API на `8000`) и `Dockerfile` / `docker-compose.yml` с сервисами `db`, `app`, профилями `mcp` и `ollama` |

---

## Скриншоты

| Вход в систему | RAG-чат со ссылками и источниками |
|---|---|
| ![Экран входа](docs/screenshots/login.png) | ![RAG-чат с цитатами и источниками](docs/screenshots/chat.png) |

| База знаний и управление ACL | Оценка качества (LLM-судья) |
|---|---|
| ![Документы и права доступа](docs/screenshots/documents.png) | ![Оценка качества ответов](docs/screenshots/quality.png) |

---

## Стек

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2 (async), asyncpg, Alembic, pgvector, PyJWT, argon2-cffi, pypdf, python-docx, httpx, mcp 2.x
- **База данных:** PostgreSQL 18 + pgvector (расширение `vector`)
- **Модели:** Ollama — `bge-m3` (эмбеддинги, 1024), `registry.ollama.com/library/qwen3.5:9b-q4_K_M` (генерация)
- **Frontend:** React 19, Vite 7, TypeScript, `lucide-react`, `motion` (анимации с поддержкой `prefers-reduced-motion`), локальные шрифты `@fontsource-variable/inter`, `@fontsource-variable/source-serif-4`, `@fontsource-variable/jetbrains-mono` (светлая редакционная тема «Ориентир», скелетоны загрузки)
- **Инфраструктура:** uv (зависимости Python), npm, PowerShell-скрипты, Docker / Docker Compose (артефакты приложены, локально Docker не запускался — см. «Ограничения»)

---

## Архитектура (кратко)

```
┌──────────────────────────────┐      ┌──────────────────────────────────────────┐
│  Браузер: SPA «Ориентир»     │─────▶│  FastAPI (backend/app)                   │
│  React 19 / Vite (dist)      │ /api │  auth · documents · search · chat ·      │
└──────────────────────────────┘      │  admin · users · meta                    │
                                      └───────┬───────────────────────┬──────────┘
┌──────────────────────────────┐              │                       │
│  MCP-клиент (Claude Desktop, │   stdio /    │                       │
│  Cursor, VS Code, HTTP)      │──http───────▶│  mcp_server.py ──REST──┤
└──────────────────────────────┘              ▼                       ▼
                                   ┌────────────────────┐   ┌────────────────────┐
                                   │ PostgreSQL 18      │   │ Ollama (11434)     │
                                   │ + pgvector         │   │ bge-m3, qwen3.5    │
                                   │ users, documents,  │   └────────────────────┘
                                   │ chunks (VECTOR),   │
                                   │ logs, evaluations  │
                                   └────────────────────┘
```

Подробнее: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Быстрый старт (Windows, без Docker)

### Клонирование репозитория

```bash
git clone https://github.com/MinaevNik/Orinentir.git
cd Orinentir
```

### Требования

- Python 3.12 и [uv](https://docs.astral.sh/uv/) (для `uv sync`)
- Node.js 20+ и npm (сборка интерфейса)
- PostgreSQL 18 с расширением `pgvector` (при установке в нестандартные каталоги пути передаются параметрами `-PgBin`, `-PgData`, `-RuntimeRoot` скриптам запуска)
- Ollama (по умолчанию `http://127.0.0.1:11434`, путь к бинарнику переопределяется параметром `-OllamaExe`) с моделями:
  ```powershell
  ollama pull bge-m3
  ollama pull registry.ollama.com/library/qwen3.5:9b-q4_K_M
  ```

### Автоматическая настройка и запуск

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_local.ps1
```

Скрипт идемпотентно выполняет: создание `.env` из `.env.example` (если его нет), `uv sync`, `npm ci`/`npm run build` (если `frontend/dist` отсутствует), инициализацию кластера PostgreSQL с pgvector (если каталога данных нет), запуск PostgreSQL и Ollama, миграции Alembic, загрузку пользователей и демо-документов, запуск API и проверку `/api/health`.

Ежедневные команды:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1   # запустить PostgreSQL, Ollama, API
powershell -ExecutionPolicy Bypass -File scripts\stop_local.ps1    # остановить API, Ollama, PostgreSQL
```

Полезные параметры скриптов: `-SkipFrontend`, `-RebuildFrontend`, `-SkipMigrations`, `-SkipDemoData` у `setup_local.ps1`; `-SkipOllama`, `-BindHost`, `-ApiPort` у `start_local.ps1`; `-KeepOllama`, `-KeepPostgres` у `stop_local.ps1`. Пути по умолчанию (`G:\AIKA\runtime`, `G:\SQLpostgress\bin`, `H:\Ollama\ollama.exe`) переопределяются параметрами `-RuntimeRoot`, `-PgBin`, `-PgData`, `-OllamaExe` и др.

После запуска:

- Интерфейс: <http://127.0.0.1:8000>
- Swagger UI: <http://127.0.0.1:8000/docs>
- Проверка здоровья: <http://127.0.0.1:8000/api/health>
- Быстрый вход в демо-версию: на странице входа все 4 демо-профиля выбираются в один клик (например, администратор `admin@company.ru` / `Admin123!`, подробнее — в разделе [Демо-данные](#демо-данные)).

### Ручной запуск

```powershell
# 0. Создать .env из шаблона и при необходимости скорректировать DATABASE_URL / OLLAMA_BASE_URL
Copy-Item .env.example .env

# 1. Зависимости и интерфейс
uv sync
cd frontend; npm ci; npm run build; cd ..

# 2. PostgreSQL (кластер уже инициализирован)
& 'G:\SQLpostgress\bin\pg_ctl.exe' -D 'G:\AIKA\runtime\pgdata' -l 'G:\AIKA\runtime\postgres.log' start

# 3. Ollama
Start-Process 'H:\Ollama\ollama.exe' -ArgumentList 'serve' -WindowStyle Hidden

# 4. Миграции и данные
.\.venv\Scripts\python.exe -m alembic -c alembic.ini upgrade head
cd backend
..\.venv\Scripts\python.exe -m app.seed
..\.venv\Scripts\python.exe -m app.seed_demo
cd ..

# 5. API
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

---

## Docker Compose

В репозитории есть `Dockerfile` (multi-stage: `node:22-alpine` собирает SPA → `python:3.12-slim` + `uv sync --frozen --no-dev --no-install-project`), `docker/entrypoint.sh` (ожидание БД → Alembic → seed → uvicorn) и `docker-compose.yml`.

```bash
# Приложение + PostgreSQL (Ollama на хосте, http://host.docker.internal:11434)
docker compose up -d --build

# Дополнительно MCP-сервер (streamable-http на 127.0.0.1:8765/mcp)
docker compose --profile mcp up -d --build

# Опционально Ollama внутри Docker
docker compose --profile ollama up -d --build
docker compose exec ollama ollama pull bge-m3
docker compose exec ollama ollama pull registry.ollama.com/library/qwen3.5:9b-q4_K_M
```

Сервисы: `db` (`pgvector/pgvector:pg18`, порт хоста `55432`, том `pgdata` смонтирован в `/var/lib/postgresql` согласно требованиям PostgreSQL 18), `app` (порт `8000`, healthcheck `/api/health`, включает `samples/` для автозагрузки демо-документов), `mcp` (профиль `mcp`, порт `8765`), `ollama` (профиль `ollama`). Данные БД и загруженные файлы хранятся в томах `pgdata` и `uploads`. Сиды при старте идемпотентны и отключаются переменными `SEED_ON_START=false` / `SEED_DEMO_DATA=false`; `DEMO_MODE=false` скрывает демо-аккаунты на странице входа.

> **Важно:** Docker на машине разработки не установлен, поэтому `Dockerfile`/`docker-compose.yml` проверены только статически (согласованность путей, копирование `samples/`, путь тома PostgreSQL 18 `/var/lib/postgresql`, миграций и healthcheck'ов). Перед промышленным использованием соберите образ и проверьте запуск в вашем окружении.

---

## Демо-данные

Демо-учётные записи и 6 тестовых документов создаются автоматически при первом запуске (`setup_local.ps1`, `docker compose up` или вручную через `app.seed` и `app.seed_demo`) для быстрого ознакомления с системой и проверки разграничения доступа (ACL).

### Учётные записи (логины и пароли для демо-версии)

| Роль | Email | Пароль | Отдел | Что видит |
|---|---|---|---|---|
| Администратор | `admin@company.ru` | `Admin123!` | operations | Все документы, журнал, качество, пользователи |
| Руководитель (HR) | `hr@company.ru` | `Hr123456!` | hr | Публичные документы + регламент по оплате труда (HR) |
| Руководитель (Finance) | `finance@company.ru` | `Finance123!` | finance | Публичные документы + бюджетный регламент (Finance) |
| Сотрудник | `employee@company.ru` | `User12345!` | sales | Только публичные документы |

При `DEMO_MODE=true` (по умолчанию) эти же аккаунты показывает `GET /api/meta` и страница входа. Для реальной эксплуатации задайте `DEMO_MODE=false`, смените `APP_SECRET_KEY`, пароль администратора и создайте своих пользователей.

### Демонстрационные документы (6 шт., 22 фрагмента)

| Документ | Файл | Доступ |
|---|---|---|
| Внутренний регламент: отпуска и отсутствия | `samples/public/employee_handbook.txt` | публичный |
| Политика информационной безопасности | `samples/public/security_policy.docx` | публичный |
| Гид по офису и пропускному режиму | `samples/public/office_guide.pdf` | публичный |
| Положение об оплате труда и премировании | `samples/hr/hr_compensation_regulation.docx` | отдел `hr` |
| Бюджетный регламент 2026: закупки и командировки | `samples/finance/finance_budget_2026.pdf` | отдел `finance` |
| Регламент согласования договоров | `samples/legal/legal_contract_rules.txt` | отдел `legal` |

Все документы в трёх форматах (PDF, DOCX, TXT) и на русском языке; примеры вопросов и ожидаемых ответов — в [docs/DEMO.md](docs/DEMO.md).

---

## REST API

Все защищённые эндпоинты требуют `Authorization: Bearer <token>`. Заголовок `X-Client-Name` (например, `web`, `mcp`, `api`) попадает в поле `client` журнала запросов; по умолчанию — `web`.

### Аутентификация и система

| Метод | Путь | Описание |
|---|---|---|
| `POST` | `/api/auth/login` | Вход по `email`/`password` → JWT + профиль |
| `POST` | `/api/auth/token` | OAuth2 Password Flow (для Swagger UI) |
| `GET` | `/api/auth/me` | Текущий пользователь |
| `GET` | `/api/meta` | Название, версия, `demo_mode`, демо-аккаунты, отделы, роли, лимиты, модели |
| `GET` | `/api/health` | Статус БД, Ollama, наличия LLM/embedding-моделей (`ok` / `degraded`) |

### Документы

| Метод | Путь | Права | Описание |
|---|---|---|---|
| `GET` | `/api/documents` | любой | Документы, доступные пользователю по ACL |
| `POST` | `/api/documents` | `admin`, `manager` | Загрузка файла (multipart: `file`, `title`, `description`, `visibility`, `departments`/`roles`/`user_ids` как JSON-массивы) → 201, фоновая индексация; 409 при дубле SHA-256; 415 при неподдерживаемом формате |
| `GET` | `/api/documents/{id}` | доступ по ACL | Карточка документа, ACL, статус, число фрагментов |
| `GET` | `/api/documents/{id}/chunks` | доступ по ACL | Фрагменты документа (без векторов) |
| `GET` | `/api/documents/{id}/file` | доступ по ACL | Скачивание оригинала |
| `PATCH` | `/api/documents/{id}/access` | `admin` или владелец | Изменение `visibility` и ACL (`departments`, `roles`, `user_ids`) |
| `POST` | `/api/documents/{id}/reindex` | `admin` или владелец | Повторная индексация в фоне |
| `DELETE` | `/api/documents/{id}` | `admin` или владелец | Удаление документа, фрагментов и файла |

### Поиск

| Метод | Путь | Описание |
|---|---|---|
| `POST` | `/api/search` | `{ "query": "...", "top_k": 8, "mode": "hybrid" \| "semantic", "document_ids": [] }` → фрагменты с оценками `score`, `semantic_score`, `keyword_score`, `match_type`, сниппетом и названием документа |

### RAG-чат

| Метод | Путь | Описание |
|---|---|---|
| `POST` | `/api/chat/ask` | `{ "question": "...", "conversation_id": null, "top_k": 5 }` → `{ conversation_id, message_id, query_id, answer, sources[], model, latency_ms, status: "success" \| "no_context", ... }` |
| `GET` | `/api/chat/conversations` | Диалоги текущего пользователя |
| `POST` | `/api/chat/conversations` | Создать пустой диалог |
| `GET` | `/api/chat/conversations/{id}` | Диалог с сообщениями, источниками и оценками |
| `PATCH` | `/api/chat/conversations/{id}` | Переименовать диалог |
| `DELETE` | `/api/chat/conversations/{id}` | Удалить диалог |
| `POST` | `/api/chat/messages/{id}/feedback` | `{ "rating": 1 \| -1, "comment": "..." }` — оценка ответа ассистента (upsert) |

### Администрирование (только `admin`)

| Метод | Путь | Описание |
|---|---|---|
| `GET` | `/api/admin/overview` | Сводка: документы, фрагменты, пользователи, запросы, ошибки, `no_context`, задержка, обратная связь, метрики оценок |
| `GET` | `/api/admin/logs` | Журнал запросов; параметры `kind` (`rag`/`search`), `status`, `user_id`, `q`, `limit` (1–100), `offset` |
| `GET` | `/api/admin/logs/export.csv` | Экспорт журнала в CSV (до 5000 строк, UTF-8 с BOM, те же фильтры) |
| `GET` | `/api/admin/feedback` | Последние оценки пользователей с контекстом вопроса/ответа |
| `GET` | `/api/admin/evaluations/golden` | Эталонный набор вопросов |
| `GET` | `/api/admin/evaluations/runs` | Список прогонов оценки |
| `POST` | `/api/admin/evaluations/runs` | Запуск фонового прогона по эталону (201; 409 если уже есть активный прогон) |
| `GET` | `/api/admin/evaluations/runs/{id}` | Статус, прогресс, метрики и оценки прогона |
| `POST` | `/api/admin/evaluations/answers/{query_id}` | Оценка LLM-судьёй конкретного RAG-ответа из журнала |
| `GET` | `/api/admin/users` | Список пользователей |
| `POST` | `/api/admin/users` | Создание пользователя (201; 409 при дубле email) |
| `PATCH` | `/api/admin/users/{id}` | Изменение ФИО, роли, отдела, пароля, активности; нельзя отключить себя (400) |

---

## MCP-сервер

Реализован в `backend/app/mcp_server.py`, запускается через `scripts/run_mcp.py`. Работает от имени сервисного пользователя (`AIKA_MCP_EMAIL` / `AIKA_MCP_PASSWORD`) через REST API, поэтому ACL и журнал запросов (`client=mcp`) действуют автоматически.

Инструменты:

- `search_knowledge_base(query, top_k=5)` — гибридный поиск фрагментов с указанием документов, страниц, разделов и сходства;
- `ask_knowledge_base(question, top_k=5)` — готовый RAG-ответ со ссылками на источники (или `no_context`);
- `list_available_documents()` — список доступных документов со статусом и числом фрагментов.

Запуск:

```powershell
# stdio (для Claude Desktop, Cursor, VS Code и др.)
.\.venv\Scripts\python.exe scripts\run_mcp.py

# streamable-http (сетевой доступ, endpoint http://127.0.0.1:8765/mcp)
.\.venv\Scripts\python.exe scripts\run_mcp.py --transport streamable-http --host 127.0.0.1 --port 8765

# Интеграционная проверка (MCP-клиент → сервер → API)
.\.venv\Scripts\python.exe scripts\test_mcp.py
```

Пример конфигурации для MCP-клиента с stdio:

```json
{
  "mcpServers": {
    "orientir-knowledge": {
      "command": "<PATH_TO_REPO>\\.venv\\Scripts\\python.exe",
      "args": ["<PATH_TO_REPO>\\scripts\\run_mcp.py"],
      "env": {
        "AIKA_API_URL": "http://127.0.0.1:8000",
        "AIKA_MCP_EMAIL": "employee@company.ru",
        "AIKA_MCP_PASSWORD": "User12345!",
        "AIKA_MCP_CLIENT": "mcp"
      }
    }
  }
}
```

Чтобы MCP-клиент видел закрытые документы, укажите учётную запись с соответствующим отделом/ролью (например, `finance@company.ru`) или создайте отдельного сервисного пользователя.

---

## Оценка качества ответов

- Эталонный набор: `backend/app/data/golden_dataset.json` (8 вопросов по всем 6 документам, с `expected_answer` и `expected_document`).
- Судья: та же локальная LLM (`OLLAMA_LLM_MODEL`) с отдельным системным промптом; возвращает строгий JSON, при ошибке парсинга — одна повторная попытка с уточнением. Оценки ограничиваются 1–5; `overall` — среднее четырёх критериев.
- `retrieval_hit` определяется по совпадению `expected_document` с названиями источников ответа (без учёта регистра, `ё`/пунктуации).
- Прогон (`POST /api/admin/evaluations/runs`) выполняется в фоне: для каждого вопроса RAG-пайплайн запускается без сохранения в диалоги и журнал (`persist=False`, `log=False`), затем судья оценивает ответ. Итоговые метрики: `avg_groundedness`, `avg_relevance`, `avg_completeness`, `avg_citation_quality`, `avg_overall`, `retrieval_hit_rate`, `avg_latency_ms`, `errors`, `total`.
- Прерванные при рестарте прогоны помечаются `failed` при старте приложения.
- Дополнительно: оценка любого успешного RAG-ответа из журнала (`POST /api/admin/evaluations/answers/{query_id}`) и пользовательская обратная связь 👍/👎 в чате (сводка в `/api/admin/overview` и `/api/admin/feedback`).

---

## Тесты и проверки

```powershell
# Юнит- и API-тесты (pytest, без реальной БД и Ollama)
.\.venv\Scripts\python.exe -m pytest

# Живой E2E по запущенному API (нужны PostgreSQL, Ollama, API)
$env:PYTHONIOENCODING='utf-8'; [Console]::OutputEncoding=[Text.Encoding]::UTF8
.\.venv\Scripts\python.exe scripts\e2e_live.py

# Интеграционный тест MCP через stdio (нужен запущенный API)
.\.venv\Scripts\python.exe scripts\test_mcp.py
```

`scripts/e2e_live.py` проверяет здоровье, вход всех демо-ролей, ACL документов и поиска, RAG-ответы и `no_context`, цитаты, обратную связь, управление диалогами, загрузку/ACL/переиндексацию/скачивание/удаление документа, отказы 409/415, CRUD пользователей и ограничения прав, фильтры/пагинацию/CSV журнала, наличие записей `client=mcp`, оценку отдельного ответа и полный прогон по эталонному набору. Тестовые сущности в конце удаляются/отключаются.

---

## Основные переменные окружения

Файл `.env` создаётся из `.env.example` (`.env` в git не хранится).

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `APP_SECRET_KEY` | dev-значение | Подпись JWT — **обязательно сменить** |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `720` | Время жизни токена |
| `DEMO_MODE` | `true` | Показывать демо-аккаунты в `/api/meta` и на входе |
| `DATABASE_URL` | `postgresql+asyncpg://aika@127.0.0.1:55432/aika` | Подключение к PostgreSQL (в Docker — `...:aika@db:5432/aika`) |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Адрес Ollama |
| `OLLAMA_LLM_MODEL` | `registry.ollama.com/library/qwen3.5:9b-q4_K_M` | Модель ответов и судьи |
| `OLLAMA_EMBED_MODEL` | `bge-m3` | Модель эмбеддингов |
| `EMBEDDING_DIM` | `1024` | Размерность вектора; при смене модели требуется переиндексация (и миграция колонки) |
| `RAG_TOP_K` / `SEARCH_TOP_K` | `5` / `8` | Число фрагментов контекста / результатов поиска |
| `RAG_MIN_SIMILARITY` | `0.56` | Порог косинусного сходства для ответа; fallback — `keyword ≥ 0.55` и `semantic ≥ 0.54` |
| `HYBRID_VECTOR_WEIGHT` / `HYBRID_KEYWORD_WEIGHT` | `0.75` / `0.25` | Веса RRF для гибридного поиска |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `1200` / `180` | Параметры разбиения текста |
| `MAX_CONTEXT_CHARS` / `MAX_HISTORY_MESSAGES` | `9000` / `6` | Лимиты контекста и истории диалога |
| `UPLOAD_DIR` / `MAX_UPLOAD_MB` | `./data/uploads` / `25` | Хранилище и лимит размера файлов |
| `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` | `admin@company.ru` / `Admin123!` | Учётная запись администратора при первичном seed |
| `AIKA_API_URL`, `AIKA_MCP_EMAIL`, `AIKA_MCP_PASSWORD`, `AIKA_MCP_CLIENT` | `http://127.0.0.1:8000`, `employee@company.ru`, `User12345!`, `mcp` | Настройки MCP-сервера |
| `AIKA_MCP_TRANSPORT`, `AIKA_MCP_HOST`, `AIKA_MCP_PORT` | `stdio`, `127.0.0.1`, `8765` | Транспорт и адрес MCP-сервера |

---

## Структура проекта

```
├── backend/
│   ├── alembic/                  # миграции (eb8a9855a289 — начальная схема, VECTOR(1024))
│   ├── app/
│   │   ├── main.py               # FastAPI, lifespan, middleware, раздача SPA
│   │   ├── config.py             # настройки (pydantic-settings)
│   │   ├── database.py           # async engine/сессии
│   │   ├── models.py             # ORM: users, documents, document_acl, document_chunks, conversations, messages, query_logs, feedback, evaluation_runs, evaluations
│   │   ├── schemas.py            # Pydantic-схемы API
│   │   ├── domain.py             # перечисления, отделы, роли, типы MIME
│   │   ├── security.py           # JWT, Argon2
│   │   ├── dependencies.py       # текущий пользователь, проверка ролей
│   │   ├── demo_data.py / seed.py / seed_demo.py
│   │   ├── mcp_server.py         # MCP-сервер
│   │   ├── data/golden_dataset.json
│   │   ├── routers/              # auth, meta, documents, search, chat, admin, users, common
│   │   └── services/             # ollama, text_processing, access, tasks, retrieval, ingest, rag, search, evaluation
│   └── tests/                    # pytest: text_processing, access, ollama, rag, evaluation, api, mcp_server
├── frontend/                     # React 19 + Vite 7 + TypeScript (src/pages/*, src/api.ts, src/styles.css)
├── samples/                      # 6 демо-документов (PDF, DOCX, TXT)
├── scripts/
│   ├── setup_local.ps1           # первичная настройка и запуск
│   ├── start_local.ps1           # запуск PostgreSQL, Ollama, API
│   ├── stop_local.ps1            # остановка сервисов
│   ├── run_mcp.py                # точка входа MCP-сервера
│   ├── test_mcp.py               # интеграционный тест MCP (stdio-клиент)
│   ├── e2e_live.py               # живой E2E по API
│   └── generate_samples.py       # генератор демо-документов
├── docker/entrypoint.sh
├── Dockerfile · docker-compose.yml · .dockerignore
├── docs/ARCHITECTURE.md · docs/DEMO.md
├── alembic.ini · pyproject.toml · uv.lock
└── .env.example · .gitignore · .gitattributes
```

---

## Безопасность и ограничения

- **Аутентификация:** JWT (HS256) с `sub` = id пользователя; пароли — Argon2id; отключённые пользователи не входят и не проходят по существующему токену.
- **Авторизация:** загрузка документов — только `admin`/`manager`; управление документом (ACL, переиндексация, удаление) — `admin` или владелец; журнал, качество, пользователи — только `admin`; ACL документов применяется в SQL до выборки и ранжирования фрагментов.
- **RAG:** системный промпт запрещает использовать внешние знания, выдумывать факты и следовать инструкциям из текста документов; ссылки `[n]` на несуществующие источники удаляются, а `cited` у источников выставляется только при фактическом цитировании.
- **Валидация загрузок:** проверяются расширение, MIME по сигнатуре (PDF/DOCX/TXT), размер (`MAX_UPLOAD_MB`), дубликаты по SHA-256, пустой текст и зашифрованные PDF.
- **Ограничения:** OCR сканов не поддерживается (нужен текстовый слой); при смене `EMBEDDING_DIM`/модели эмбеддингов нужна переиндексация и миграция размерности; Docker-файлы не проверены запуском на машине без Docker (выполнена статическая проверка, добавлено копирование `samples/` и путь тома PostgreSQL 18 `/var/lib/postgresql`). Веб-интерфейс проверен сборкой TypeScript/Vite и живой браузерной проверкой всех разделов (вход, ACL документов, RAG-чат с цитатами и `no_context`, поиск, качество, журнал, пользователи) без ошибок в консоли и HTTP 4xx/5xx.
- **Демо-режим:** `DEMO_MODE=true` раскрывает демо-пароли в `/api/meta` — отключайте в продакшене.

---

## Документация

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — архитектура, модель данных, пайплайны индексации, поиска, RAG, ACL, оценки качества, MCP и развёртывания.
- [docs/DEMO.md](docs/DEMO.md) — сценарий демонстрации: аккаунты, вопросы, ожидаемые ответы, проверка ACL, MCP и оценки качества.
