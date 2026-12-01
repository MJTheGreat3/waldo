"""Admin storage: setting overrides and roles, each change audited in the same transaction."""

import uuid
from typing import Annotated, Protocol

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.catalog import SETTINGS_TARGET
from app.db import get_db
from app.models import AppSetting, AuditEvent, User


class AdminRepository(Protocol):
    async def overrides(self) -> dict: ...
    async def save(self, changes: dict, before: dict, admin_id: uuid.UUID) -> None: ...
    async def find_user(self, email: str) -> User | None: ...
    async def set_role(self, user: User, role: str, admin_id: uuid.UUID) -> User: ...


class SqlAdminRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def overrides(self):
        rows = await self.session.execute(select(AppSetting.key, AppSetting.value))
        return dict(rows.all())

    async def save(self, changes, before, admin_id):
        for key, value in changes.items():
            await self.session.execute(
                insert(AppSetting)
                .values(key=key, value=value, updated_by=admin_id)
                .on_conflict_do_update(
                    index_elements=[AppSetting.key],
                    set_={"value": value, "updated_by": admin_id, "updated_at": func.now()},
                )
            )
        self.session.add(
            AuditEvent(
                actor_id=admin_id,
                action="settings.update",
                target_type="settings",
                target_id=SETTINGS_TARGET,
                details={k: {"from": before[k], "to": v} for k, v in changes.items()},
            )
        )
        await self.session.commit()

    async def find_user(self, email):
        return await self.session.scalar(select(User).where(User.email == email.lower()))

    async def set_role(self, user, role, admin_id):
        before = user.role
        user.role = role
        self.session.add(
            AuditEvent(
                actor_id=admin_id,
                action="user.role",
                target_type="user",
                target_id=user.id,
                details={"from": before, "to": role},
            )
        )
        await self.session.commit()
        await self.session.refresh(user)
        return user


def get_admin(db: Annotated[AsyncSession, Depends(get_db)]) -> AdminRepository:
    return SqlAdminRepository(db)


Admin = Annotated[AdminRepository, Depends(get_admin)]
