"""Admin endpoints (FR-026, ADR-014): settings and moderator roles. Admins only;
everyone else gets 404. Every change is audited."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.accounts.deps import current_admin, get_repo
from app.accounts.repository import UserRepository
from app.admin import catalog
from app.admin.repository import Admin
from app.admin.schemas import (
    AdminUserOut,
    FindUser,
    RoleIn,
    SettingOut,
    SettingsIn,
    SettingsPage,
)
from app.models import User
from app.settings import Settings, get_settings

log = logging.getLogger("waldo.admin")
router = APIRouter(prefix="/admin", tags=["admin"])

AdminUser = Annotated[User, Depends(current_admin)]
Config = Annotated[Settings, Depends(get_settings)]
Users = Annotated[UserRepository, Depends(get_repo)]


def _page(overrides: dict, settings: Settings) -> SettingsPage:
    values = catalog.effective(overrides, settings)
    return SettingsPage(
        items=[
            SettingOut(
                key=s.key,
                label=s.label,
                help=s.help,
                kind="int" if s.kind is int else "float",
                minimum=s.minimum,
                maximum=s.maximum,
                value=values[s.key],
                default=s.default(settings),
                changed=s.key in overrides,
            )
            for s in catalog.CATALOG
        ]
    )


@router.get("/settings")
async def get_app_settings(_: AdminUser, admin: Admin, settings: Config) -> SettingsPage:
    return _page(await admin.overrides(), settings)


@router.put("/settings")
async def update_settings(
    body: SettingsIn, user: AdminUser, admin: Admin, settings: Config
) -> SettingsPage:
    fields: dict[str, str] = {}
    changes: dict[str, float | int] = {}
    for key, raw in body.values.items():
        spec = catalog.BY_KEY.get(key)
        if spec is None:
            fields[key] = "Unknown setting"
            continue
        if spec.kind is int and raw != int(raw):
            fields[key] = "Must be a whole number"
            continue
        value = int(raw) if spec.kind is int else round(float(raw), 3)
        if not spec.minimum <= value <= spec.maximum:
            fields[key] = f"Must be between {spec.minimum:g} and {spec.maximum:g}"
            continue
        changes[key] = value
    if fields:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            [{"loc": ["body", "values", k], "msg": v} for k, v in fields.items()],
        )
    overrides = await admin.overrides()
    before = catalog.effective(overrides, settings)
    after = {**before, **changes}
    problems = catalog.check(after)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, " ".join(problems))
    changed = {k: v for k, v in changes.items() if before[k] != v or k not in overrides}
    if changed:
        await admin.save(changed, before, user.id)
        log.info("settings changed", extra={"keys": sorted(changed)})
    return _page({**overrides, **changed}, settings)


def _user_out(u: User) -> AdminUserOut:
    return AdminUserOut(
        id=u.id, email=u.email, display_name=u.display_name, role=u.role, status=u.status
    )


@router.post("/users/find")
async def find_user(body: FindUser, _: AdminUser, admin: Admin) -> AdminUserOut:
    """By exact email only: no listing of every account."""
    found = await admin.find_user(body.email)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No account with that email")
    return _user_out(found)


@router.post("/users/{user_id}/role")
async def set_role(
    user_id: uuid.UUID, body: RoleIn, user: AdminUser, admin: Admin, users: Users
) -> AdminUserOut:
    target = await users.get_by_id(user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == user.id or target.role == "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins' roles are changed in the database")
    if target.role != body.role:
        target = await admin.set_role(target, body.role, user.id)
        log.info("role changed", extra={"user_id": str(target.id), "role": body.role})
    return _user_out(target)
