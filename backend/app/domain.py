"""Доменные перечисления и справочники."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    MANAGER = "manager"
    EMPLOYEE = "employee"


class Visibility(StrEnum):
    PUBLIC = "public"
    RESTRICTED = "restricted"


class DocStatus(StrEnum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class AclSubjectType(StrEnum):
    DEPARTMENT = "department"
    ROLE = "role"
    USER = "user"


class QueryKind(StrEnum):
    RAG = "rag"
    SEARCH = "search"


class QueryStatus(StrEnum):
    SUCCESS = "success"
    NO_CONTEXT = "no_context"
    ERROR = "error"


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


DEPARTMENTS: list[dict[str, str]] = [
    {"code": "hr", "label": "HR и персонал"},
    {"code": "finance", "label": "Финансы"},
    {"code": "legal", "label": "Юридический отдел"},
    {"code": "it", "label": "IT и безопасность"},
    {"code": "sales", "label": "Продажи"},
    {"code": "marketing", "label": "Маркетинг"},
    {"code": "operations", "label": "Операционная деятельность"},
]
DEPARTMENT_CODES = {item["code"] for item in DEPARTMENTS}
DEPARTMENT_LABELS = {item["code"]: item["label"] for item in DEPARTMENTS}

ROLE_LABELS: dict[str, str] = {
    Role.ADMIN.value: "Администратор",
    Role.MANAGER.value: "Руководитель",
    Role.EMPLOYEE.value: "Сотрудник",
}

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}
MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
}
