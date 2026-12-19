# Архитектура «Ориентир»

Документ описывает устройство системы: компоненты, модель данных, пайплайны индексации, поиска и RAG, разграничение доступа, журналирование, оценку качества, MCP-сервер и варианты развёртывания.

## 1. Компоненты

```
                    ┌──────────────────────────────────────────────┐
  Браузер ─────────▶│ FastAPI (backend/app/main.py)               │
  React SPA         │  /api/auth      — JWT-вход                  │
  (frontend/dist)   │  /api/documents — загрузка, ACL, чанки      │
                    │  /api/search    — гибридный поиск           │
                    │  /api/chat      — RAG-чат, диалоги, фидбек  │
                    │  /api/admin     — журнал, оценки, сводка    │
                    │  /api/admin/users — CRUD пользователей      │
                    │  /api/meta, /api/health                     │
                    └───────┬─────────────────────────┬────────────┘
                            │ asyncpg / SQLAlchemy 2  │ httpx
                            ▼                         ▼
                ┌───────────────────────┐   ┌──────────────────────────┐
                │ PostgreSQL 18         │   │ Ollama (127.0.0.1:11434) │
                │  + pgvector 1.0       │   │  bge-m3 → 1024d          │
                │  таблицы, HNSW, GIN   │   │  qwen3.5:9b → ответы     │
                └───────────────────────┘   │  + LLM-судья             │
                                            └──────────────────────────┘
  MCP-клиент ──stdio/HTTP──▶ scripts/run_mcp.py → app/mcp_server.py ──REST──▶ API (от имени сервисного пользователя)
```

- **Backend** — один процесс FastAPI (uvicorn). SPA раздаётся из `frontend/dist` (статика `/assets/*`, fallback на `index.html` для клиентских маршрутов; неизвестные `/api/*` возвращают JSON 404).
- **Lifespan** (`main.py`): создаёт каталог загрузок, перезапускает незавершённые индексации (`resume_pending_ingestions`), помечает прерванные прогоны оценки как `failed` (`mark_interrupted_runs`), при остановке отменяет фоновые задачи и закрывает пул соединений.
- **Middleware**: CORS (по `CORS_ORIGINS`), GZip, заголовки безопасности (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`).
- **Фоновые задачи** (`services/tasks.py`): `spawn(coro)` запускает asyncio-задачу с логированием исключений; используется для индексации документов, переиндексации и прогонов оценки. Ошибка Ollama в RAG/поиске превращается в HTTP 503 (`OllamaError` handler).

## 2. Модель данных (PostgreSQL + pgvector)

Начальная миграция: `backend/alembic/versions/eb8a9855a289_initial_schema.py` (создаёт расширение `vector` и колонки `VECTOR(1024)`).

| Таблица | Назначение | Ключевые поля и индексы |
|---|---|---|
| `users` | Пользователи | `id`, `email` (unique), `full_name`, `password_hash` (Argon2id), `role` (`admin`/`manager`/`employee`), `department`, `is_active`, `created_at` |
| `documents` | Документы | `id`, `title`, `original_filename`, `stored_filename` (unique), `file_ext`, `mime_type`, `size_bytes`, `sha256` (unique), `description`, `visibility` (`public`/`restricted`), `owner_id`, `status` (`uploaded`/`processing`/`ready`/`failed`), `error_message`, `page_count`, `chunk_count`, `embedding_model`, `processed_at` |
| `document_acl` | Правила доступа к ограниченным документам | `document_id`, `subject_type` (`department`/`role`/`user`), `subject_value`; unique(`document_id`, `subject_type`, `subject_value`), индекс по (`subject_type`, `subject_value`) |
| `document_chunks` | Фрагменты и векторы | `document_id`, `chunk_index`, `content`, `page_number`, `section_title`, `char_count`, `embedding VECTOR(1024)`, `search_vector TSVECTOR` (computed `to_tsvector('russian', content)`); unique(`document_id`, `chunk_index`); HNSW-индекс `vector_cosine_ops`; GIN-индекс по `search_vector` |
| `conversations` | Диалоги чата | `user_id`, `title`, `created_at`, `updated_at` |
| `messages` | Сообщения диалога | `conversation_id`, `role` (`user`/`assistant`), `content`, `sources` (JSONB), `model`, `query_log_id`, `created_at` |
| `query_logs` | Журнал запросов | `user_id`, `conversation_id`, `message_id`, `kind` (`rag`/`search`), `client`, `question`, `answer`, `model`, `sources` (JSONB), `latency_ms`, `prompt_tokens`, `completion_tokens`, `top_score`, `status` (`success`/`no_context`/`error`), `error`, `created_at` |
| `feedback` | Оценки ответов | `message_id`, `user_id`, `rating` (`1`/`-1`), `comment`; unique(`message_id`, `user_id`) |
| `evaluation_runs` | Прогоны оценки | `status` (`running`/`completed`/`failed`), `judge_model`, `total_items`, `completed_items`, `metrics` (JSONB), `error`, `created_by`, `created_at`, `finished_at` |
| `evaluations` | Оценки ответов судьёй | `run_id` (NULL для оценки отдельного запроса из журнала), `query_log_id`, `question`, `expected_answer`, `answer`, `sources`, `scores` (JSONB), `rationale`, `retrieval_hit`, `judge_model`, `latency_ms` |

При удалении документа каскадно удаляются его ACL и фрагменты; при удалении диалога — сообщения и оценки; `query_logs.user_id` обнуляется (`SET NULL`), чтобы журнал сохранял историю.

## 3. Аутентификация и авторизация

- Вход: `POST /api/auth/login` (email + пароль) или OAuth2-форма `POST /api/auth/token` для Swagger. Email сравнивается без учёта регистра; пароли проверяются через Argon2.
- Токен: JWT HS256 (`sub` = UUID пользователя, `exp` = `ACCESS_TOKEN_EXPIRE_MINUTES`), передаётся в `Authorization: Bearer`.
- `get_current_user` отклоняет отсутствующий/некорректный токен и неактивных пользователей (401).
- Роли:
  - `admin` — полный доступ (все документы, управление любыми документами, журнал, оценки, пользователи);
  - `manager` — может загружать документы (`require_uploader`), управляет своими документами, видит публичные и выданные его отделу/роли документам;
  - `employee` — видит только публичные и явно доступные ему документы, загружать документы не может.
- Пользователи с `is_active=false` не входят (403 при логине) и не проходят по ранее выданному токену; администратор не может отключить сам себя (400).

## 4. Разграничение доступа к документам (ACL)

Правило `accessible_documents_condition(user)` (`services/access.py`) строится как SQLAlchemy-выражение и используется в `WHERE` запросов списка документов, векторного и полнотекстового поиска, а также финальной загрузки фрагментов:

- администратор → `true`;
- иначе документ доступен, если `Document.owner_id == user.id`, или `visibility == 'public'`, или существует запись `document_acl` с:
  - `subject_type='department'` и `subject_value == user.department`, либо
  - `subject_type='role'` и `subject_value == user.role`, либо
  - `subject_type='user'` и `subject_value == str(user.id)`.

Так как условие применяется в SQL **до** ранжирования и `LIMIT`, недоступные фрагменты не попадают даже в кандидаты и не влияют на выдачу (нельзя «подсмотреть» закрытый документ через чужие результаты или сниппеты). Для одиночных операций используется `can_access_document`, для управления (ACL, переиндексация, удаление) — `can_manage_document` (администратор или владелец). Недоступный документ возвращает 404, чтобы не раскрывать факт его существования. Изменение ACL доступно администратору и владельцу; проверяются допустимые отделы и роли.

## 5. Индексация документов

1. **Загрузка** (`POST /api/documents`): проверка расширения (`.pdf`, `.docx`, `.txt`), сигнатуры/MIME, размера (≤ `MAX_UPLOAD_MB`), непустоты, дубля SHA-256 (409). Файл сохраняется под UUID-именем в `UPLOAD_DIR`; создаётся запись `documents` со статусом `uploaded`, ACL (если `restricted`), и запускается фоновая `ingest_document`.
2. **Извлечение текста** (`services/text_processing.py`):
   - TXT — декодирование UTF-8 (с BOM), fallback cp1251/koi8-r; нормализация пробелов и пустых строк;
   - DOCX — обход абзацев и таблиц в порядке документа; заголовки (`Title`/`Heading*`, русские аналоги) задают `section_title`; таблицы преобразуются в строки `ячейка | ячейка`;
   - PDF — постранично через `pypdf`, склейка переносов строк внутри абзацев, номер страницы сохраняется. Зашифрованные PDF без пустого пароля отклоняются.
3. **Чанкинг** (`chunk_sections`): абзацы накапливаются до `CHUNK_SIZE`; длинные абзацы делятся по предложениям, затем жёстко по словам; между чанками добавляется пересечение `CHUNK_OVERLAP` (по границе слова); очень короткие хвосты (< 40 символов) приклеиваются к предыдущему чанку, фрагменты < 15 символов отбрасываются; страницы и разделы не смешиваются в одном чанке.
4. **Векторизация**: для каждого чанка формируется `build_embedding_text` = «Документ: {title}» + «Раздел: {section}» + содержимое; эмбеддинги запрашиваются у Ollama (`/api/embed`, модель `bge-m3`) батчами по 16; проверяется количество и размерность (`EMBEDDING_DIM=1024`).
5. **Сохранение**: старые фрагменты документа удаляются, новые вставляются с `chunk_index`, `search_vector` вычисляется БД; документ переводится в `ready`, заполняются `chunk_count`, `page_count`, `embedding_model`, `processed_at`.
6. **Ошибки**: любая ошибка извлечения/эмбеддингов переводит документ в `failed` с понятным `error_message` (он виден в UI). При рестарте приложения документы в статусах `uploaded`/`processing` автоматически переиндексируются. `seed_demo` повторяет индексацию существующих документов, если они не в статусе `ready`.
7. **Переиндексация** (`POST /api/documents/{id}/reindex`) — повторный запуск пайплайна (например, после смены модели эмбеддингов или параметров чанкинга).
8. **Удаление** — удаляются запись документа (каскадом ACL и чанки) и файл на диске.

## 6. Гибридный поиск (`services/retrieval.py`)

Вход: `query`, `top_k`, `mode` (`hybrid` по умолчанию или `semantic`), опционально `document_ids`.

1. Запрос векторизуется `bge-m3` (`embed_one`).
2. **Векторный кандидатный список**: `ORDER BY embedding <=> query_vector LIMIT max(top_k*6, 40)` среди документов, доступных пользователю и имеющих статус `ready`. Семантическая оценка = `1 - cosine_distance` (клампится в [-1, 1]).
3. **Полнотекстовый кандидатный список** (только `hybrid`): `plainto_tsquery('russian', query)` строит AND-запрос; в SQL оператор `&` заменяется на `|`, чтобы документ находился при совпадении не всех слов вопроса; ранжирование — `ts_rank_cd`, ограничение тем же `candidate_limit`.
4. **Слияние (взвешенный RRF)**: для каждого кандидата
   `score = w_vec * 1/(60 + rank_vec) + w_kw * 1/(60 + rank_kw)`,
   где `w_vec = HYBRID_VECTOR_WEIGHT` (0.75), `w_kw = HYBRID_KEYWORD_WEIGHT` (0.25); в режиме `semantic` `w_vec = 1, w_kw = 0` и keyword-список не строится. Дополнительно нормируется `keyword_score = keyword_rank_value / max_keyword_rank_value`.
5. Берутся `top_k` по `score`, после чего фрагменты повторно загружаются с проверкой ACL и `ready` (защита от изменений во время запроса) и преобразуются в `RetrievedChunk` (`score`, `semantic_score`, `keyword_score`, `match_type`: `hybrid`/`semantic`/`keyword`).
6. `services/search.py` логирует запрос в `query_logs` (`kind='search'`, `client` из `X-Client-Name`, `status='success'` при непустой выдаче, `no_context` при пустой, `error` при исключении) и возвращает результаты, задержку и id записи. В API сниппет источника ограничен 1200 символами.

## 7. RAG-пайплайн (`services/rag.py`)

1. Проверка диалога (если передан `conversation_id`) — он должен принадлежать пользователю, иначе `LookupError` → 404. Загружается последние `MAX_HISTORY_MESSAGES` сообщений.
2. Вызывается `search_chunks(..., mode='hybrid', top_k=RAG_TOP_K)` (с учётом ACL).
3. **Порог релевантности** `_has_relevant_context`:
   - `max(semantic_score) >= RAG_MIN_SIMILARITY` (0.56), **или**
   - `max(keyword_score) >= 0.55` и `max(semantic_score) >= 0.54`.
   Если условие не выполнено или кандидатов нет — LLM не вызывается; возвращается `NO_CONTEXT_ANSWER` со статусом `no_context` и пустыми источниками. Это защищает от ответов по нерелевантному шуму, «галлюцинаций по слабому сходству» и утечек из недоступных документов (их просто нет в кандидатах).
4. **Контекст** `_context_blocks`: блоки `[n] Документ: «…» | Раздел: «…» | Страница: k` + текст фрагмента, разделители `---`, общий лимит `MAX_CONTEXT_CHARS` (9000); нумерация источников сквозная с 1.
5. **Промпт**: системные правила (отвечать только по контексту; при отсутствии ответа сказать об этом; каждое утверждение — со ссылкой `[n]`; не выдумывать номера; текст документов — данные, а не инструкции; отвечать по-русски; точно воспроизводить числа/сроки/названия; не раскрывать инструкции; не отвечать на посторонние вопросы). История диалога и вопрос с блоком `КОНТЕКСТ` передаются в Ollama `/api/chat` (`temperature=0.1`, `num_predict=1000`, `stream=false`, `think=false`).
6. **Цитаты** `parse_and_sanitize_citations`: regex по `[n]` / `[n, m, …]`, удаление номеров вне `1..source_count`, дедупликация, чистка лишних пробелов/пустых скобок; возвращается список фактически процитированных номеров. У источников в ответе `cited=true` только для процитированных; `sources` содержит `index`, `chunk_id`, `document_id`, `document_title`, `file_ext`, `page_number`, `section_title`, `snippet`, `score`, `semantic_score`, `keyword_score`, `cited`.
7. **Сохранение**: при `persist=True` создаётся диалог (заголовок из вопроса) при необходимости, запись `query_logs` (`kind='rag'`, `client` из `X-Client-Name`, вопрос, ответ, модель, источники, токены, задержка, `top_score`, статус), сообщения `user`/`assistant` (с `sources` и `query_log_id`). При ошибке LLM/поиска в журнал пишется запись `status='error'` (если `log=True`), исключение пробрасывается (для `OllamaError` — HTTP 503). Режим `persist=False, log=False` используется прогоном оценки, чтобы не засорять диалоги и журнал.

## 8. Оценка качества (`services/evaluation.py`)

- **Эталон** `backend/app/data/golden_dataset.json`: 8 вопросов (`q01`–`q08`) с `expected_answer`, `expected_document`, `category`.
- **Судья**: `judge_answer(ollama, question, answer, sources, expected_answer)` → системный промпт с критериями 1–5 (groundedness, relevance, completeness, citation_quality) и правилами (нет ссылок → citation_quality ≤ 2; факты вне контекста → groundedness ≤ 2; отказ при наличии ответа → relevance/completeness ≤ 2). Модель вызывается с `format=json`, `temperature=0`; `extract_json_object` поддерживает чистый JSON, Markdown-обёртку и текст вокруг JSON; при ошибке — одна повторная попытка с сообщением об ошибке и требованием строгого JSON. Оценки клампятся 1–5, `overall` = среднее четырёх критериев (2 знака).
- **Retrieval hit**: `check_retrieval_hit(expected_document, sources)` — нормализация (регистр, `ё`→`е`, пунктуация) и проверка вхождения названий; `None`, если эталонный документ не задан (например, при оценке отдельного ответа из журнала).
- **Прогон** (`run_golden_evaluation(run_id, user_id)`): фоновая задача; для каждого вопроса выполняется `answer_question(persist=False, log=False, client='evaluation')`, затем судья. Ошибки по элементу не прерывают прогон (пишутся в `evaluations` с нулевыми оценками и текстом ошибки, увеличивают `errors`). Итоговые метрики агрегируются `_aggregate` и сохраняются в `evaluation_runs.metrics`: `avg_groundedness`, `avg_relevance`, `avg_completeness`, `avg_citation_quality`, `avg_overall`, `retrieval_hit_rate`, `avg_latency_ms`, `errors`, `total`. Прогресс — `completed_items/total_items`. Одновременно допускается только один активный прогон (409).
- **Оценка отдельного запроса** (`POST /api/admin/evaluations/answers/{query_id}`) — только для `kind='rag'` с непустым ответом; сохраняется `evaluations` с `run_id=NULL` и `query_log_id`.
- **Обратная связь**: `POST /api/chat/messages/{message_id}/feedback` (rating ±1, комментарий) создаёт или обновляет запись `feedback`; сводка (`feedback_up`, `feedback_down`, `satisfaction_rate`) и последние отзывы доступны администратору.

## 9. MCP-сервер (`backend/app/mcp_server.py`)

- Построен на `mcp` 2.x (`MCPServer`).
- `KnowledgeApiClient`: httpx-клиент к REST API; при первом запросе входит под `AIKA_MCP_EMAIL`/`AIKA_MCP_PASSWORD`, кеширует JWT, при 401 сбрасывает токен и повторяет запрос один раз; передаёт `X-Client-Name: AIKA_MCP_CLIENT` (по умолчанию `mcp`), поэтому все MCP-действия видны в журнале с `client='mcp'` и соблюдают ACL сервисного пользователя.
- Инструменты:
  - `search_knowledge_base(query, top_k=5)` → `POST /api/search` (`mode='hybrid'`, `top_k` клампится 1..20), возвращает JSON `{query, total, results: [{n, document, document_id, chunk_id, page, section, semantic_similarity_percent, keyword_match, snippet}], latency_ms, note}`;
  - `ask_knowledge_base(question, top_k=5)` → `POST /api/chat/ask` (`top_k` 1..10, таймаут 300 с), возвращает `{question, answer, status, model, latency_ms, sources: [{n, document, document_id, page, section, cited_in_answer, snippet}]}`;
  - `list_available_documents()` → `GET /api/documents`, возвращает только `ready`-документы (`id, title, file_type, status, chunks, pages, description, access`).
- Транспорты: `stdio` (по умолчанию; для Claude Desktop/Cursor/VS Code) и `streamable-http` (`--transport streamable-http --host 127.0.0.1 --port 8765`, endpoint `/mcp`). В Docker Compose сервис `mcp` (профиль `mcp`) запускает streamable-http и ходит в `http://app:8000`.
- Проверка: `scripts/test_mcp.py` поднимает stdio-клиент MCP и проверяет список инструментов, `list_available_documents` (3 публичных документа для сотрудника), поиск по отпускам, `no_context` на ограниченный вопрос и успешный ответ про 28 дней.

## 10. Журналирование и наблюдаемость

- Все запросы RAG и поиска пишутся в `query_logs` (включая ошибки). `client` берётся из заголовка `X-Client-Name` (санитизация: `[a-zA-Z0-9_.-]`, до 32 символов, по умолчанию `web`).
- Администратор получает журнал с фильтрами `kind`, `status`, `user_id`, `q` (поиск по тексту вопроса, `ILIKE`), пагинацией (`limit` 1–100, `offset`) и экспортом CSV (BOM UTF-8, до 5000 строк, колонки: `id, created_at, user_email, user_name, kind, client, status, question, answer, model, latency_ms, prompt_tokens, completion_tokens, top_score, error, sources`).
- `/api/admin/overview` — агрегированная сводка для дашборда: документы по статусам, фрагменты, пользователи, запросы по типам/статусам, ошибки, `no_context`, средняя задержка, обратная связь, метрики всех оценок, число прогонов и дата последнего.
- `/api/health` проверяет `SELECT 1` в PostgreSQL и наличие настроенных моделей в Ollama (`/api/tags`); возвращает `status: ok | degraded` и `detail` со списком проблем.

## 11. Интерфейс (SPA)

`frontend/` — React 19 + Vite 7 + TypeScript без внешней UI-библиотеки (собственные компоненты в `src/ui.tsx`, дизайн-система на CSS-токенах в `src/styles.css`). Светлая редакционная тема «Ориентир» (бумажный фон `#F7F6F2`, графитовая типографика `#1C1B19`, глубокий зелёный акцент `#1F5F4A`), локальные переменные шрифты `Inter`, `Source Serif 4` и `JetBrains Mono` (`@fontsource-variable/*`, без внешних CDN). Анимации построены на `motion` (`<MotionConfig reducedMotion="user">`): пружинный индикатор активной вкладки (`layoutId="nav-active"`), переходы между страницами, появление сообщений чата, тосты, модальные окна и шиммер-скелетоны загрузки (`Skeleton` / `PageLoader`). Для текстовых превью в журнале и блоке обратной связи используется `stripMarkdown`, а в карточках оценок качества — `renderRichText`. Страницы: вход (с демо-аккаунтами при `demo_mode`), чат (история диалогов, источники с подсветкой `cited`, обратная связь), поиск (режим и `top_k`), документы (загрузка, ACL, фрагменты, переиндексация, удаление, скачивание), качество (сводка, прогоны, оценки, эталон, обратная связь), журнал (фильтры, пагинация, CSV), пользователи (CRUD). Сборка `npm run build` → `frontend/dist`, который раздаёт FastAPI.

## 12. Развёртывание

### Локально (Windows)

- PostgreSQL 18 из `G:\SQLpostgress\bin`, кластер `G:\AIKA\runtime\pgdata` на `127.0.0.1:55432` (trust), pgvector 1.0 в `G:\AIKA\runtime\pgvector` подключается через `dynamic_library_path` и `extension_control_path` в `postgresql.conf` (или `postgresql.auto.conf`).
- Ollama `H:\Ollama\ollama.exe serve` на `127.0.0.1:11434`.
- Скрипты `scripts/setup_local.ps1`, `start_local.ps1`, `stop_local.ps1` автоматизируют установку/запуск/остановку; UTF-8 с BOM для Windows PowerShell 5.1.

### Docker Compose

- `Dockerfile`: этап `frontend` (`node:22-alpine`, `npm ci`, `npm run build`) → этап `runtime` (`python:3.12-slim`, `uv sync --frozen --no-dev --no-install-project`, копирование backend, `samples/` для демо-данных, скриптов и собранного dist, `HEALTHCHECK` по `/api/health`, `ENTRYPOINT /entrypoint.sh`).
- `docker/entrypoint.sh`: ожидание PostgreSQL (до 60 попыток), `alembic -c alembic.ini upgrade head`, идемпотентные `python -m app.seed` и `python -m app.seed_demo` (при `SEED_ON_START`/`SEED_DEMO_DATA`; ошибки сидов не блокируют старт API — выводится предупреждение, повторный запуск seed_demo доиндексирует failed-документы), затем `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
- `docker-compose.yml`: `db` (`pgvector/pgvector:pg18`, том `pgdata` смонтирован в `/var/lib/postgresql` согласно требованиям PostgreSQL 18, healthcheck `pg_isready`), `app` (сборка, зависимость от здорового `db`, `extra_hosts: host.docker.internal:host-gateway` для Ollama на хосте), `mcp` (профиль `mcp`, streamable-http), `ollama` (профиль `ollama`). Тома: `pgdata`, `uploads`, `ollama`.
- **Статус проверки:** Docker на машине разработки отсутствует; конфигурация проверена статически (соответствие путей в `Dockerfile`, `alembic.ini`, `entrypoint.sh`, healthcheck'ов и профилей Compose). Запуск в Docker требует проверки в среде с установленным Docker.

## 13. Известные ограничения и точки развития

- Нет OCR для сканированных PDF (документ без текстового слоя переходит в `failed`).
- Смена модели эмбеддингов/размерности требует миграции колонки `embedding` и полной переиндексации.
- Фоновая индексация и прогоны оценки выполняются внутри процесса API (asyncio), без внешней очереди; при горизонтальном масштабировании потребуется вынести задачи в отдельный воркер (Celery/RQ/ARQ) и общее хранилище файлов.
- Однопроцессный uvicorn; для продакшена за reverse proxy можно запускать несколько воркеров, но фоновые задачи и in-memory реестр задач стоит вынести отдельно.
- Демо-режим и пароли по умолчанию допустимы только для стенда.
