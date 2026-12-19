"""Демонстрационные пользователи (используются seed-скриптом и страницей входа в demo-режиме)."""

from __future__ import annotations

from typing import Any

from app.config import get_settings

settings = get_settings()

DEMO_USERS: list[dict[str, Any]] = [
    {
        "email": settings.seed_admin_email,
        "password": settings.seed_admin_password,
        "full_name": "Алексей Смирнов",
        "role": "admin",
        "department": "operations",
        "role_label": "Администратор",
        "description": "Полный доступ: все документы, журнал запросов, оценка качества и управление пользователями.",
    },
    {
        "email": "hr@company.ru",
        "password": "Hr123456!",
        "full_name": "Анна Соколова",
        "role": "manager",
        "department": "hr",
        "role_label": "HR-менеджер",
        "description": "Видит общедоступные документы и регламенты HR; может загружать свои документы.",
    },
    {
        "email": "finance@company.ru",
        "password": "Finance123!",
        "full_name": "Дмитрий Волков",
        "role": "manager",
        "department": "finance",
        "role_label": "Финансовый менеджер",
        "description": "Видит общедоступные документы и бюджетный регламент финансового отдела.",
    },
    {
        "email": "employee@company.ru",
        "password": "User12345!",
        "full_name": "Мария Орлова",
        "role": "employee",
        "department": "sales",
        "role_label": "Сотрудник",
        "description": "Видит только общедоступные документы. Идеальный профиль для проверки ACL.",
    },
]

DEMO_DOCUMENTS: list[dict[str, Any]] = [
    {
        "path": "samples/public/employee_handbook.txt",
        "title": "Внутренний регламент: отпуска и отсутствия",
        "description": "Отпуска, больничные, удалённая работа, отгулы и выходные.",
        "visibility": "public",
        "departments": [],
        "roles": [],
        "owner_email": "hr@company.ru",
    },
    {
        "path": "samples/public/security_policy.docx",
        "title": "Политика информационной безопасности",
        "description": "Пароли, MFA, корпоративные устройства, инциденты ИБ и работа с конфиденциальными данными.",
        "visibility": "public",
        "departments": [],
        "roles": [],
        "owner_email": "admin@company.ru",
    },
    {
        "path": "samples/public/office_guide.pdf",
        "title": "Гид по офису и пропускному режиму",
        "description": "Рабочее время, гостевые пропуска, парковка, переговорные и кухня.",
        "visibility": "public",
        "departments": [],
        "roles": [],
        "owner_email": "hr@company.ru",
    },
    {
        "path": "samples/hr/hr_compensation_regulation.docx",
        "title": "Положение об оплате труда и премировании",
        "description": "Заработная плата, квартальные и годовые премии, индексация, материальная помощь.",
        "visibility": "restricted",
        "departments": ["hr"],
        "roles": [],
        "owner_email": "hr@company.ru",
    },
    {
        "path": "samples/finance/finance_budget_2026.pdf",
        "title": "Бюджетный регламент 2026: закупки и командировки",
        "description": "Лимиты согласования закупок, командировочные расходы, представительские расходы.",
        "visibility": "restricted",
        "departments": ["finance"],
        "roles": [],
        "owner_email": "finance@company.ru",
    },
    {
        "path": "samples/legal/legal_contract_rules.txt",
        "title": "Регламент согласования договоров",
        "description": "Сроки юридической экспертизы, порядок подписания и хранения договоров.",
        "visibility": "restricted",
        "departments": ["legal"],
        "roles": [],
        "owner_email": "admin@company.ru",
    },
]


def get_demo_accounts() -> list[dict[str, Any]]:
    return [
        {
            "role": user["role"],
            "role_label": user["role_label"],
            "email": user["email"],
            "password": user["password"],
            "full_name": user["full_name"],
            "description": user["description"],
        }
        for user in DEMO_USERS
    ]
