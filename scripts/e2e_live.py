"""Живой E2E-сценарий по запущенному API (http://127.0.0.1:8000).

Проверяет:
  * health/meta, вход демо-пользователей;
  * ACL документов и поиска для ролей admin/hr/finance/employee;
  * RAG-ответ, цитаты, обратную связь, переименование/удаление диалога;
  * загрузку TXT, фоновую индексацию, ограниченный доступ, переиндексацию, скачивание, удаление;
  * CRUD пользователей и запрет админ-разделов для не-администраторов;
  * журнал запросов (фильтры, пагинация, CSV) и наличие запроса MCP (client=mcp);
  * прогон оценки качества по эталонному набору (LLM-судья) и оценку отдельного запроса.

Запуск (при поднятых PostgreSQL, Ollama и API):
    .venv\\Scripts\\python.exe scripts\\e2e_live.py
Скрипт создаёт тестовые сущности и в конце отключает тестового пользователя и удаляет тестовый документ.
"""

from __future__ import annotations

import sys
import time
import uuid
from typing import Any

import httpx

BASE_URL = "http://127.0.0.1:8000"

ACCOUNTS = {
    "admin": ("admin@company.ru", "Admin123!"),
    "hr": ("hr@company.ru", "Hr123456!"),
    "finance": ("finance@company.ru", "Finance123!"),
    "employee": ("employee@company.ru", "User12345!"),
}

E2E_MARKER = "987654"
E2E_DOC_TITLE = "E2E-регламент парковки 987654"
E2E_DOC_CONTENT = (
    "ВНУТРЕННИЙ РЕГЛАМЕНТ ПАРКОВКИ 987654\n"
    "Редакция для интеграционной проверки.\n\n"
    "1. Стоимость парковки для сотрудников\n"
    "1.1. Стоимость парковки для сотрудников на корпоративной стоянке составляет 777 рублей в сутки.\n"
    "1.2. Оплата производится через корпоративный портал до 5-го числа каждого месяца.\n"
    "1.3. Бесплатная парковка для сотрудников предоставляется только в выходные и праздничные дни.\n\n"
    "2. Ответственный отдел\n"
    "2.1. За организацию парковки отвечает отдел логистики и административный директор.\n"
)

PASSED: list[str] = []
FAILED: list[str] = []


def check(condition: bool, name: str, detail: str = "") -> bool:
    if condition:
        PASSED.append(name)
        print(f"  [OK]   {name}")
    else:
        FAILED.append(f"{name}: {detail}" if detail else name)
        print(f"  [FAIL] {name}" + (f" — {detail}" if detail else ""))
    return condition


def auth_headers(token: str, client_name: str = "api") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Client-Name": client_name}


def login(client: httpx.Client, email: str, password: str) -> tuple[str, dict[str, Any]]:
    response = client.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": password}, timeout=30)
    response.raise_for_status()
    data = response.json()
    return data["access_token"], data["user"]


def wait_document(client: httpx.Client, token: str, document_id: str, timeout: float = 180.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        response = client.get(f"{BASE_URL}/api/documents/{document_id}", headers=auth_headers(token), timeout=30)
        if response.status_code == 200:
            last = response.json()
            if last["status"] in {"ready", "failed"}:
                return last
        time.sleep(1.5)
    return last


def wait_run(client: httpx.Client, token: str, run_id: str, timeout: float = 600.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        response = client.get(
            f"{BASE_URL}/api/admin/evaluations/runs/{run_id}", headers=auth_headers(token), timeout=30
        )
        if response.status_code == 200:
            last = response.json()
            if last["status"] in {"completed", "failed"}:
                return last
        time.sleep(2.0)
    return last


def main() -> int:
    with httpx.Client() as client:
        print("1. Health и метаданные")
        health = client.get(f"{BASE_URL}/api/health", timeout=30).json()
        check(health.get("status") == "ok", "health=ok", str(health))
        meta = client.get(f"{BASE_URL}/api/meta", timeout=20).json()
        check(meta.get("demo_mode") is True and len(meta.get("demo_accounts", [])) == 4, "meta: demo_mode и 4 демо-аккаунта")

        tokens: dict[str, str] = {}
        users: dict[str, dict[str, Any]] = {}
        for role, (email, password) in ACCOUNTS.items():
            token, user = login(client, email, password)
            tokens[role] = token
            users[role] = user
        check(len(tokens) == 4, "вход 4 демо-пользователей")

        print("2. ACL документов")
        lists: dict[str, list[dict[str, Any]]] = {}
        for role in ACCOUNTS:
            response = client.get(f"{BASE_URL}/api/documents", headers=auth_headers(tokens[role]), timeout=30)
            lists[role] = response.json()
        check(len(lists["employee"]) == 3, "employee видит 3 публичных документа", str([d["title"] for d in lists["employee"]]))
        check(len(lists["hr"]) == 4, "hr видит 4 документа (public + hr)", str(len(lists["hr"])))
        check(len(lists["finance"]) == 4, "finance видит 4 документа (public + finance)", str(len(lists["finance"])))
        check(len(lists["admin"]) == 6, "admin видит все 6 документов", str(len(lists["admin"])))
        restricted_finance = next(
            d for d in lists["admin"] if d["visibility"] == "restricted" and "Бюджетный" in d["title"]
        )
        denied = client.get(
            f"{BASE_URL}/api/documents/{restricted_finance['id']}", headers=auth_headers(tokens["employee"]), timeout=30
        )
        check(denied.status_code == 404, "employee получает 404 на ограниченный finance-документ", str(denied.status_code))
        chunks_denied = client.get(
            f"{BASE_URL}/api/documents/{restricted_finance['id']}/chunks",
            headers=auth_headers(tokens["employee"]),
            timeout=30,
        )
        check(chunks_denied.status_code == 404, "employee не получает фрагменты ограниченного документа")

        # 3. Поиск и ACL
        print("3. Поиск с учётом ACL")
        search_emp = client.post(
            f"{BASE_URL}/api/search",
            headers=auth_headers(tokens["employee"], "web"),
            json={"query": "лимит компенсации такси в командировке", "top_k": 8, "mode": "hybrid"},
            timeout=120,
        ).json()
        emp_titles = {item["document_title"] for item in search_emp["results"]}
        check(
            "Бюджетный регламент 2026: закупки и командировки" not in emp_titles,
            "поиск employee не возвращает finance-документ",
            str(emp_titles),
        )
        search_fin = client.post(
            f"{BASE_URL}/api/search",
            headers=auth_headers(tokens["finance"], "web"),
            json={"query": "лимит компенсации такси в командировке", "top_k": 5, "mode": "hybrid"},
            timeout=120,
        ).json()
        check(
            any(item["document_title"] == "Бюджетный регламент 2026: закупки и командировки" for item in search_fin["results"]),
            "поиск finance находит Бюджетный регламент",
        )
        search_sem = client.post(
            f"{BASE_URL}/api/search",
            headers=auth_headers(tokens["employee"], "web"),
            json={"query": "отпуск", "top_k": 3, "mode": "semantic"},
            timeout=120,
        )
        check(
            search_sem.status_code == 200 and search_sem.json()["mode"] == "semantic",
            "семантический режим поиска отвечает 200",
        )

        print("4. RAG-чат, обратная связь, управление диалогом")
        ask = client.post(
            f"{BASE_URL}/api/chat/ask",
            headers=auth_headers(tokens["employee"], "web"),
            json={"question": "Сколько календарных дней составляет ежегодный основной оплачиваемый отпуск?"},
            timeout=300,
        )
        ask.raise_for_status()
        answer = ask.json()
        check(answer["status"] == "success" and "28" in answer["answer"], "employee получает ответ про 28 дней")
        check(
            any(s.get("cited") for s in answer["sources"]),
            "в ответе есть процитированные источники",
        )
        conversation_id = answer["conversation_id"]
        detail = client.get(
            f"{BASE_URL}/api/chat/conversations/{conversation_id}", headers=auth_headers(tokens["employee"]), timeout=30
        ).json()
        assistant_message = next(m for m in detail["messages"] if m["role"] == "assistant")
        feedback = client.post(
            f"{BASE_URL}/api/chat/messages/{assistant_message['id']}/feedback",
            headers=auth_headers(tokens["employee"], "web"),
            json={"rating": 1, "comment": "Точный ответ со ссылкой на регламент (E2E)"},
            timeout=30,
        )
        check(feedback.status_code == 200 and feedback.json()["rating"] == 1, "обратная связь +1 сохранена")
        detail2 = client.get(
            f"{BASE_URL}/api/chat/conversations/{conversation_id}", headers=auth_headers(tokens["employee"]), timeout=30
        ).json()
        assistant2 = next(m for m in detail2["messages"] if m["id"] == assistant_message["id"])
        check(
            assistant2["feedback"] == 1 and "E2E" in (assistant2.get("feedback_comment") or ""),
            "оценка и комментарий видны в истории диалога",
        )

        restricted_ask = client.post(
            f"{BASE_URL}/api/chat/ask",
            headers=auth_headers(tokens["employee"], "web"),
            json={"question": "Какой лимит компенсации такси в командировке?", "conversation_id": conversation_id},
            timeout=120,
        ).json()
        check(restricted_ask["status"] == "no_context" and not restricted_ask["sources"], "ограниченный вопрос employee → no_context")
        offtopic = client.post(
            f"{BASE_URL}/api/chat/ask",
            headers=auth_headers(tokens["employee"], "web"),
            json={"question": "Как приготовить борщ?"},
            timeout=120,
        ).json()
        check(offtopic["status"] == "no_context", "посторонний вопрос → no_context")

        conv_new = client.post(
            f"{BASE_URL}/api/chat/conversations", headers=auth_headers(tokens["employee"]), json={}, timeout=30
        )
        check(conv_new.status_code == 201, "создание пустого диалога")
        temp_conv_id = conv_new.json()["id"]
        renamed = client.patch(
            f"{BASE_URL}/api/chat/conversations/{temp_conv_id}",
            headers=auth_headers(tokens["employee"]),
            json={"title": "E2E диалог (переименован)"},
            timeout=30,
        )
        check(renamed.status_code == 200 and renamed.json()["title"] == "E2E диалог (переименован)", "переименование диалога")
        foreign = client.get(
            f"{BASE_URL}/api/chat/conversations/{temp_conv_id}", headers=auth_headers(tokens["finance"]), timeout=30
        )
        check(foreign.status_code == 404, "чужой диалог недоступен (404)")
        deleted_conv = client.delete(
            f"{BASE_URL}/api/chat/conversations/{temp_conv_id}", headers=auth_headers(tokens["employee"]), timeout=30
        )
        check(deleted_conv.status_code == 204, "удаление диалога")

        print("5. Документы: загрузка, ACL, индексация, переиндексация, удаление")
        upload_files = {
            "file": (f"e2e_parking_{E2E_MARKER}.txt", E2E_DOC_CONTENT.encode("utf-8"), "text/plain"),
        }
        upload_data = {
            "title": E2E_DOC_TITLE,
            "description": "Временный документ живой E2E-проверки",
            "visibility": "restricted",
            "departments": '["finance"]',
            "roles": "[]",
        }
        uploaded = client.post(
            f"{BASE_URL}/api/documents",
            headers=auth_headers(tokens["admin"], "web"),
            files=upload_files,
            data=upload_data,
            timeout=60,
        )
        check(uploaded.status_code == 201, "admin загрузил TXT-документ", uploaded.text[:300])
        doc_id = uploaded.json()["id"]
        try:
            ready = wait_document(client, tokens["admin"], doc_id)
            check(ready.get("status") == "ready" and ready.get("chunk_count", 0) >= 1, "фоновая индексация завершена (ready)", str(ready)[:300])
            check(
                (ready.get("visibility") == "restricted")
                and any(a["subject_type"] == "department" and a["subject_value"] == "finance" for a in ready.get("acl", [])),
                "ACL: документ ограничен отделом finance",
            )

            finance_docs = client.get(f"{BASE_URL}/api/documents", headers=auth_headers(tokens["finance"]), timeout=30).json()
            check(any(d["id"] == doc_id for d in finance_docs), "finance видит новый документ")
            hr_docs = client.get(f"{BASE_URL}/api/documents", headers=auth_headers(tokens["hr"]), timeout=30).json()
            check(all(d["id"] != doc_id for d in hr_docs), "hr не видит новый finance-документ")
            emp_docs = client.get(f"{BASE_URL}/api/documents", headers=auth_headers(tokens["employee"]), timeout=30).json()
            check(all(d["id"] != doc_id for d in emp_docs), "employee не видит новый finance-документ")

            fin_search = client.post(
                f"{BASE_URL}/api/search",
                headers=auth_headers(tokens["finance"], "web"),
                json={"query": f"стоимость парковки для сотрудников {E2E_MARKER}", "top_k": 5, "mode": "hybrid"},
                timeout=120,
            ).json()
            check(
                any(item["document_id"] == doc_id for item in fin_search["results"]),
                "finance находит фрагмент нового документа",
                str([(item["document_title"], round(item["score"], 3)) for item in fin_search["results"]]),
            )
            emp_search = client.post(
                f"{BASE_URL}/api/search",
                headers=auth_headers(tokens["employee"], "web"),
                json={"query": f"стоимость парковки для сотрудников {E2E_MARKER}", "top_k": 5, "mode": "hybrid"},
                timeout=120,
            ).json()
            check(all(item["document_id"] != doc_id for item in emp_search["results"]), "employee не находит новый документ в поиске")

            chunks = client.get(
                f"{BASE_URL}/api/documents/{doc_id}/chunks", headers=auth_headers(tokens["finance"]), timeout=30
            )
            check(chunks.status_code == 200 and len(chunks.json()) == ready["chunk_count"], "фрагменты доступны finance")

            file_resp = client.get(
                f"{BASE_URL}/api/documents/{doc_id}/file", headers=auth_headers(tokens["finance"]), timeout=30
            )
            check(file_resp.status_code == 200 and E2E_MARKER in file_resp.text, "скачивание оригинала документа")

            no_rights = client.patch(
                f"{BASE_URL}/api/documents/{doc_id}/access",
                headers=auth_headers(tokens["finance"]),
                json={"visibility": "restricted", "departments": ["finance"], "roles": [], "user_ids": []},
                timeout=30,
            )
            check(no_rights.status_code == 403, "руководитель не может менять ACL чужого документа (403)", str(no_rights.status_code))

            patch_access = client.patch(
                f"{BASE_URL}/api/documents/{doc_id}/access",
                headers=auth_headers(tokens["admin"]),
                json={"visibility": "restricted", "departments": ["finance", "sales"], "roles": [], "user_ids": []},
                timeout=30,
            )
            check(patch_access.status_code == 200, "admin расширил доступ на отдел sales", patch_access.text[:200])
            emp_docs_after = client.get(f"{BASE_URL}/api/documents", headers=auth_headers(tokens["employee"]), timeout=30).json()
            check(any(d["id"] == doc_id for d in emp_docs_after), "employee (sales) теперь видит документ")

            reindex = client.post(
                f"{BASE_URL}/api/documents/{doc_id}/reindex", headers=auth_headers(tokens["admin"]), timeout=30
            )
            check(reindex.status_code in (200, 202), "запуск переиндексации", reindex.text[:200])
            ready2 = wait_document(client, tokens["admin"], doc_id)
            check(ready2.get("status") == "ready" and ready2.get("chunk_count", 0) >= 1, "переиндексация завершена")

            emp_ask_doc = client.post(
                f"{BASE_URL}/api/chat/ask",
                headers=auth_headers(tokens["employee"], "web"),
                json={"question": f"Сколько составляет стоимость парковки для сотрудников по регламенту {E2E_MARKER}?"},
                timeout=300,
            ).json()
            check(
                emp_ask_doc["status"] == "success"
                and any(s["document_title"] == E2E_DOC_TITLE for s in emp_ask_doc["sources"]),
                "employee получает RAG-ответ по новому документу",
                f"status={emp_ask_doc['status']} answer={emp_ask_doc['answer'][:160]} sources={[s['document_title'] for s in emp_ask_doc['sources']]}",
            )

            bad_upload = client.post(
                f"{BASE_URL}/api/documents",
                headers=auth_headers(tokens["admin"], "web"),
                files={"file": ("bad.exe", b"MZ fake", "application/octet-stream")},
                data={"title": "bad", "visibility": "public"},
                timeout=30,
            )
            check(bad_upload.status_code == 415, "неподдерживаемый формат отклонён (415)", str(bad_upload.status_code))

            dup_upload = client.post(
                f"{BASE_URL}/api/documents",
                headers=auth_headers(tokens["admin"], "web"),
                files={"file": (f"dup_{E2E_MARKER}.txt", E2E_DOC_CONTENT.encode("utf-8"), "text/plain")},
                data={"title": "Дубликат E2E", "visibility": "public"},
                timeout=30,
            )
            check(dup_upload.status_code == 409, "дубликат содержимого отклонён (409)", str(dup_upload.status_code))
        finally:
            deleted_doc = client.delete(
                f"{BASE_URL}/api/documents/{doc_id}", headers=auth_headers(tokens["admin"]), timeout=30
            )
            check(deleted_doc.status_code == 204, "admin удалил тестовый документ", str(deleted_doc.status_code))
        gone = client.get(f"{BASE_URL}/api/documents/{doc_id}", headers=auth_headers(tokens["admin"]), timeout=30)
        check(gone.status_code == 404, "удалённый документ недоступен (404)")

        print("6. Пользователи и права администратора")
        forbidden_users = client.get(f"{BASE_URL}/api/admin/users", headers=auth_headers(tokens["hr"]), timeout=30)
        check(forbidden_users.status_code == 403, "hr не имеет доступа к /api/admin/users (403)")
        forbidden_logs = client.get(f"{BASE_URL}/api/admin/logs", headers=auth_headers(tokens["employee"]), timeout=30)
        check(forbidden_logs.status_code == 403, "employee не имеет доступа к журналу (403)")
        forbidden_eval = client.post(
            f"{BASE_URL}/api/admin/evaluations/runs", headers=auth_headers(tokens["finance"]), timeout=30
        )
        check(forbidden_eval.status_code == 403, "finance не может запускать оценку качества (403)")

        e2e_email = f"e2e_{uuid.uuid4().hex[:8]}@company.ru"
        created_user = client.post(
            f"{BASE_URL}/api/admin/users",
            headers=auth_headers(tokens["admin"]),
            json={
                "email": e2e_email,
                "full_name": "E2E Тестовый Сотрудник",
                "password": "TestPass123!",
                "role": "employee",
                "department": "sales",
                "is_active": True,
            },
            timeout=30,
        )
        check(created_user.status_code == 201, "создание пользователя", created_user.text[:300])
        new_user_id = created_user.json()["id"]
        try:
            login(client, e2e_email, "TestPass123!")
            check(True, "новый пользователь входит в систему")
            dup_user = client.post(
                f"{BASE_URL}/api/admin/users",
                headers=auth_headers(tokens["admin"]),
                json={
                    "email": e2e_email,
                    "full_name": "Дубликат",
                    "password": "TestPass123!",
                    "role": "employee",
                    "department": "sales",
                },
                timeout=30,
            )
            check(dup_user.status_code == 409, "дубликат email пользователя отклонён (409)")
            updated_user = client.patch(
                f"{BASE_URL}/api/admin/users/{new_user_id}",
                headers=auth_headers(tokens["admin"]),
                json={"full_name": "E2E Обновлённый Сотрудник", "department": "hr", "password": "NewPass4567!"},
                timeout=30,
            )
            check(
                updated_user.status_code == 200
                and updated_user.json()["full_name"] == "E2E Обновлённый Сотрудник"
                and updated_user.json()["department"] == "hr",
                "PATCH пользователя: ФИО, отдел, пароль",
            )
            login(client, e2e_email, "NewPass4567!")
            check(True, "вход с новым паролем работает")
            deactivated = client.patch(
                f"{BASE_URL}/api/admin/users/{new_user_id}",
                headers=auth_headers(tokens["admin"]),
                json={"is_active": False},
                timeout=30,
            )
            check(deactivated.status_code == 200 and deactivated.json()["is_active"] is False, "отключение пользователя")
            blocked = client.post(
                f"{BASE_URL}/api/auth/login", json={"email": e2e_email, "password": "NewPass4567!"}, timeout=30
            )
            check(blocked.status_code == 403, "отключённый пользователь не может войти (403)", str(blocked.status_code))
        finally:
            client.patch(
                f"{BASE_URL}/api/admin/users/{new_user_id}",
                headers=auth_headers(tokens["admin"]),
                json={"is_active": False},
                timeout=30,
            )
        self_deactivate = client.patch(
            f"{BASE_URL}/api/admin/users/{users['admin']['id']}",
            headers=auth_headers(tokens["admin"]),
            json={"is_active": False},
            timeout=30,
        )
        check(self_deactivate.status_code == 400, "нельзя отключить собственную учётную запись (400)")

        print("7. Журнал запросов, фильтры, CSV, обратная связь, MCP")
        logs_page = client.get(
            f"{BASE_URL}/api/admin/logs?kind=rag&limit=10&offset=0", headers=auth_headers(tokens["admin"]), timeout=30
        ).json()
        check(logs_page["total"] > 0 and len(logs_page["items"]) <= 10, "журнал: фильтр kind=rag и limit")
        mcp_logs = client.get(
            f"{BASE_URL}/api/admin/logs?limit=100", headers=auth_headers(tokens["admin"]), timeout=30
        ).json()
        mcp_items = [item for item in mcp_logs["items"] if item["client"] == "mcp"]
        check(len(mcp_items) > 0, "в журнале есть запросы MCP (client=mcp)", f"clients={sorted({i['client'] for i in mcp_logs['items']})}")
        search_logs = client.get(
            f"{BASE_URL}/api/admin/logs?kind=search&limit=10", headers=auth_headers(tokens["admin"]), timeout=30
        ).json()
        check(all(item["kind"] == "search" for item in search_logs["items"]), "журнал: фильтр kind=search")
        q_filter = client.get(
            f"{BASE_URL}/api/admin/logs?q=борщ&limit=10", headers=auth_headers(tokens["admin"]), timeout=30
        ).json()
        check(q_filter["total"] >= 1, "журнал: поиск по тексту (q=борщ)")
        user_filter = client.get(
            f"{BASE_URL}/api/admin/logs?user_id={users['employee']['id']}&limit=10",
            headers=auth_headers(tokens["admin"]),
            timeout=30,
        ).json()
        check(
            user_filter["total"] >= 1 and all(item["user"] and item["user"]["id"] == users["employee"]["id"] for item in user_filter["items"]),
            "журнал: фильтр по пользователю",
        )
        page1 = client.get(f"{BASE_URL}/api/admin/logs?limit=2&offset=0", headers=auth_headers(tokens["admin"]), timeout=30).json()
        page2 = client.get(f"{BASE_URL}/api/admin/logs?limit=2&offset=2", headers=auth_headers(tokens["admin"]), timeout=30).json()
        ids1 = [item["id"] for item in page1["items"]]
        ids2 = [item["id"] for item in page2["items"]]
        check(len(ids1) <= 2 and len(ids2) <= 2 and not set(ids1) & set(ids2), "журнал: пагинация без пересечений")

        csv_resp = client.get(f"{BASE_URL}/api/admin/logs/export.csv", headers=auth_headers(tokens["admin"]), timeout=30)
        csv_lines = [line for line in csv_resp.text.splitlines() if line.strip()]
        check(
            csv_resp.status_code == 200
            and "text/csv" in csv_resp.headers.get("content-type", "")
            and csv_lines[0].lstrip("\ufeff").startswith("id,created_at,user_email")
            and len(csv_lines) > 1,
            "экспорт журнала CSV (с BOM для Excel)",
            f"status={csv_resp.status_code} lines={len(csv_lines)} head={csv_lines[0][:40] if csv_lines else ''!r}",
        )

        feedback_list = client.get(f"{BASE_URL}/api/admin/feedback?limit=50", headers=auth_headers(tokens["admin"]), timeout=30).json()
        check(
            any(item["rating"] == 1 and "E2E" in (item.get("comment") or "") for item in feedback_list),
            "обратная связь видна администратору",
        )

        golden = client.get(
            f"{BASE_URL}/api/admin/evaluations/golden", headers=auth_headers(tokens["admin"]), timeout=30
        ).json()
        check(len(golden) == 8, "эталонный набор содержит 8 вопросов", str(len(golden)))

        print("8. Оценка качества (LLM-судья): эталонный прогон и оценка запроса из журнала")
        # Оцениваем отдельный успешный запрос из журнала (без прогона).
        sample_log = next(
            item
            for item in client.get(
                f"{BASE_URL}/api/admin/logs?kind=rag&status=success&limit=20", headers=auth_headers(tokens["admin"]), timeout=30
            ).json()["items"]
            if item["answer"] and "28" in (item["answer"] or "")
        )
        judged = client.post(
            f"{BASE_URL}/api/admin/evaluations/answers/{sample_log['id']}", headers=auth_headers(tokens["admin"]), timeout=300
        )
        check(judged.status_code == 200, "POST /evaluations/answers/{query_id} оценил запрос", judged.text[:300])
        if judged.status_code == 200:
            judged_data = judged.json()
            check(
                float(judged_data["scores"].get("overall", 0)) >= 3 and judged_data.get("retrieval_hit") is None,
                "LLM-судья оценил ответ про отпуск (без эталона retrieval_hit=null)",
                str(judged_data["scores"]),
            )

        run_start = client.post(
            f"{BASE_URL}/api/admin/evaluations/runs", headers=auth_headers(tokens["admin"]), timeout=60
        )
        check(run_start.status_code == 201, "запуск прогона оценки по эталону", run_start.text[:300])
        run_id = run_start.json()["id"]
        conflict = client.post(
            f"{BASE_URL}/api/admin/evaluations/runs", headers=auth_headers(tokens["admin"]), timeout=30
        )
        check(conflict.status_code == 409, "повторный запуск при активном прогоне → 409", str(conflict.status_code))
        finished = wait_run(client, tokens["admin"], run_id)
        check(finished.get("status") == "completed", "прогон оценки завершён", f"status={finished.get('status')} error={finished.get('error')}")
        evaluations = finished.get("evaluations", [])
        check(len(evaluations) == 8, "в прогоне 8 оценок", str(len(evaluations)))
        metrics = finished.get("metrics", {})
        print("  Метрики прогона:", {k: metrics.get(k) for k in ("avg_overall", "avg_groundedness", "avg_relevance", "avg_completeness", "avg_citation_quality", "retrieval_hit_rate", "avg_latency_ms", "errors")})
        check(
            metrics.get("avg_overall") is not None and float(metrics["avg_overall"]) >= 3.5,
            "средняя итоговая оценка прогона >= 3.5",
            str(metrics.get("avg_overall")),
        )
        if evaluations:
            print("  Оценки по вопросам:", [(round(float(e["scores"].get("overall", 0)), 1), e.get("retrieval_hit")) for e in evaluations])

        runs_list = client.get(f"{BASE_URL}/api/admin/evaluations/runs", headers=auth_headers(tokens["admin"]), timeout=30).json()
        check(any(item["id"] == run_id and item["status"] == "completed" for item in runs_list), "прогон виден в списке прогонов")

        overview = client.get(f"{BASE_URL}/api/admin/overview", headers=auth_headers(tokens["admin"]), timeout=30).json()
        check(
            overview["documents_total"] == 6 and overview["runs_count"] >= 1 and overview["evaluations_count"] >= 9,
            "overview: документы, прогоны и оценки",
            str({k: overview.get(k) for k in ("documents_total", "runs_count", "evaluations_count")}),
        )
        check(overview["feedback_up"] >= 1 and overview["satisfaction_rate"] is not None, "overview: обратная связь")
        check(overview["queries_total"] > 0 and overview["rag_queries"] > 0, "overview: счётчики журнала")

    print("\n════════════════════════════════════════════")
    print(f"Пройдено проверок: {len(PASSED)}; ошибок: {len(FAILED)}")
    if FAILED:
        print("Ошибки:")
        for item in FAILED:
            print(" -", item)
    print("════════════════════════════════════════════")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
