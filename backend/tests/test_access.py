"""Юнит-тесты правил разграничения доступа (ACL)."""

from __future__ import annotations

import uuid

from sqlalchemy.dialects import postgresql

from app.models import Document, DocumentAcl, User
from app.services.access import (
    accessible_documents_condition,
    can_access_document,
    can_manage_document,
)


def _user(role: str, department: str) -> User:
    return User(
        id=uuid.uuid4(),
        email=f"{role}-{department}@company.ru",
        full_name="Тестовый Пользователь",
        password_hash="not-used",
        role=role,
        department=department,
        is_active=True,
    )


def _document(owner: User, visibility: str = "restricted", acl: list[tuple[str, str]] | None = None) -> Document:
    doc = Document(
        id=uuid.uuid4(),
        title="Документ",
        original_filename="doc.txt",
        stored_filename=f"{uuid.uuid4().hex}.txt",
        file_ext=".txt",
        mime_type="text/plain",
        size_bytes=10,
        sha256=uuid.uuid4().hex * 2,
        visibility=visibility,
        owner_id=owner.id,
    )
    doc.owner = owner
    doc.acl_entries = [
        DocumentAcl(document_id=doc.id, subject_type=kind, subject_value=value) for kind, value in (acl or [])
    ]
    return doc


def test_admin_has_access_to_any_document() -> None:
    admin = _user("admin", "operations")
    owner = _user("employee", "sales")
    doc = _document(owner, visibility="restricted")
    assert can_access_document(admin, doc) is True
    assert can_manage_document(admin, doc) is True


def test_owner_can_access_and_manage_own_document() -> None:
    owner = _user("employee", "sales")
    doc = _document(owner, visibility="restricted")
    assert can_access_document(owner, doc) is True
    assert can_manage_document(owner, doc) is True


def test_public_document_is_available_to_everyone() -> None:
    owner = _user("manager", "finance")
    reader = _user("employee", "sales")
    doc = _document(owner, visibility="public")
    assert can_access_document(reader, doc) is True
    assert can_manage_document(reader, doc) is False


def test_restricted_document_requires_matching_acl() -> None:
    owner = _user("admin", "operations")
    doc = _document(owner, visibility="restricted", acl=[("department", "finance")])

    finance = _user("manager", "finance")
    sales = _user("employee", "sales")
    assert can_access_document(finance, doc) is True
    assert can_access_document(sales, doc) is False
    assert can_manage_document(finance, doc) is False


def test_acl_matches_by_role_and_user_id() -> None:
    owner = _user("admin", "operations")
    by_role = _document(owner, acl=[("role", "manager")])
    by_user = _document(owner, acl=[("user", str(uuid.uuid4()))])

    manager = _user("manager", "legal")
    employee = _user("employee", "sales")
    assert can_access_document(manager, by_role) is True
    assert can_access_document(employee, by_role) is False

    allowed = _user("employee", "sales")
    by_user.acl_entries = [DocumentAcl(document_id=by_user.id, subject_type="user", subject_value=str(allowed.id))]
    assert can_access_document(allowed, by_user) is True
    assert can_access_document(employee, by_user) is False


def test_accessible_condition_for_admin_is_true() -> None:
    admin = _user("admin", "operations")
    sql = str(accessible_documents_condition(admin).compile(dialect=postgresql.dialect())).strip().lower()
    assert sql == "true"


def test_accessible_condition_for_user_filters_in_sql() -> None:
    employee = _user("employee", "sales")
    compiled = accessible_documents_condition(employee).compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()

    assert "documents.owner_id" in sql
    assert "documents.visibility" in sql
    assert "exists" in sql
    assert "document_acl.subject_type" in sql
    values = list(compiled.params.values())
    assert employee.department in values
    assert employee.role in values
    assert str(employee.id) in values
    assert "public" in values
