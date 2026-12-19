"""Правила разграничения доступа к документам (ACL).

Условие применяется непосредственно в SQL-запросах поиска и списков, поэтому
недоступные фрагменты не попадают даже в кандидаты на выдачу.
"""

from __future__ import annotations

from sqlalchemy import ColumnElement, and_, exists, or_, true
from sqlalchemy.sql import select

from app.domain import AclSubjectType, Role, Visibility
from app.models import Document, DocumentAcl, User


def accessible_documents_condition(user: User) -> ColumnElement[bool]:
    if user.role == Role.ADMIN.value:
        return true()

    acl_match = exists(
        select(DocumentAcl.id).where(
            and_(
                DocumentAcl.document_id == Document.id,
                or_(
                    and_(
                        DocumentAcl.subject_type == AclSubjectType.DEPARTMENT.value,
                        DocumentAcl.subject_value == user.department,
                    ),
                    and_(
                        DocumentAcl.subject_type == AclSubjectType.ROLE.value,
                        DocumentAcl.subject_value == user.role,
                    ),
                    and_(
                        DocumentAcl.subject_type == AclSubjectType.USER.value,
                        DocumentAcl.subject_value == str(user.id),
                    ),
                ),
            )
        )
    )
    return or_(
        Document.owner_id == user.id,
        Document.visibility == Visibility.PUBLIC.value,
        acl_match,
    )


def can_access_document(user: User, document: Document, check_acl: bool = False) -> bool:
    """Проверка доступа к уже загруженному документу.

    check_acl=False используется, когда acl_entries подгружены через selectinload.
    """
    if user.role == Role.ADMIN.value or document.owner_id == user.id:
        return True
    if document.visibility == Visibility.PUBLIC.value:
        return True
    entries = document.acl_entries if check_acl else getattr(document, "acl_entries", [])
    for entry in entries or []:
        if entry.subject_type == AclSubjectType.DEPARTMENT.value and entry.subject_value == user.department:
            return True
        if entry.subject_type == AclSubjectType.ROLE.value and entry.subject_value == user.role:
            return True
        if entry.subject_type == AclSubjectType.USER.value and entry.subject_value == str(user.id):
            return True
    return False


def can_manage_document(user: User, document: Document) -> bool:
    return user.role == Role.ADMIN.value or document.owner_id == user.id
