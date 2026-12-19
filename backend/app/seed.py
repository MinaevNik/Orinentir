"""Идемпотентная инициализация демо-пользователей. Запуск: python -m app.seed (из каталога backend)."""

from __future__ import annotations

import asyncio

from sqlalchemy import func, select

from app.database import SessionLocal, engine
from app.demo_data import DEMO_USERS
from app.models import User
from app.security import hash_password


async def seed_users() -> list[str]:
    created: list[str] = []
    async with SessionLocal() as db:
        for spec in DEMO_USERS:
            email = str(spec["email"]).strip().lower()
            existing = (
                await db.execute(select(User.id).where(func.lower(User.email) == email))
            ).scalar_one_or_none()
            if existing is not None:
                continue
            db.add(
                User(
                    email=email,
                    full_name=spec["full_name"],
                    password_hash=hash_password(spec["password"]),
                    role=spec["role"],
                    department=spec["department"],
                    is_active=True,
                )
            )
            created.append(email)
        await db.commit()
    return created


async def _main() -> None:
    created = await seed_users()
    print(f"Seed users: created {len(created)} account(s)" + (f": {', '.join(created)}" if created else " (already seeded)"))
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main())
