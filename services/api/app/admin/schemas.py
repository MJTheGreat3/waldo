"""Admin bodies (FR-026)."""

import uuid
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class SettingOut(BaseModel):
    key: str
    label: str
    help: str
    kind: Literal["float", "int"]
    minimum: float
    maximum: float
    value: float | int
    default: float | int
    changed: bool = Field(description="Whether an admin has overridden the default")


class SettingsPage(BaseModel):
    items: list[SettingOut]


class SettingsIn(BaseModel):
    values: dict[str, float] = Field(description="Keys to change and their new values")


class AdminUserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: str
    status: str


class FindUser(BaseModel):
    email: EmailStr


class RoleIn(BaseModel):
    role: Literal["user", "moderator"]
