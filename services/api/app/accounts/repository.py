"""User storage. Routes depend on UserRepository so tests can swap it out."""

import uuid
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User


class EmailTaken(Exception):
    pass


class UserRepository(Protocol):
    async def get_by_email(self, email: str) -> User | None: ...
    async def get_by_id(self, user_id: uuid.UUID) -> User | None: ...
    async def create(self, email: str, display_name: str, password_hash: str) -> User: ...
    async def record_login(self, user: User, new_hash: str | None = None) -> None: ...
    async def update(self, user: User, *, display_name: str | None = None,
                     password_hash: str | None = None) -> User: ...
    async def delete(self, user: User) -> None: ...


class SqlUserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_email(self, email: str) -> User | None:
        result = await self.session.execute(select(User).where(User.email == email.lower()))
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self.session.get(User, user_id)

    async def create(self, email: str, display_name: str, password_hash: str) -> User:
        user = User(email=email.lower(), display_name=display_name, password_hash=password_hash)
        self.session.add(user)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise EmailTaken(email) from exc
        await self.session.refresh(user)
        return user

    async def record_login(self, user: User, new_hash: str | None = None) -> None:
        user.last_login_at = datetime.now(UTC)
        if new_hash:
            user.password_hash = new_hash
        await self.session.commit()

    async def update(
        self, user: User, *, display_name: str | None = None, password_hash: str | None = None
    ) -> User:
        if display_name is not None:
            user.display_name = display_name
        if password_hash is not None:
            user.password_hash = password_hash
        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def delete(self, user: User) -> None:
        """Delete the user. Their listings, photo rows and listing history go with
        them (ON DELETE CASCADE); events they made on others' listings keep the
        event and lose the actor (ON DELETE SET NULL)."""
        await self.session.delete(user)
        await self.session.commit()
