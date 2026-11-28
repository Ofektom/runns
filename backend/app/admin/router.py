"""Admin user management (owner only). Every write is audited."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.auth import service
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.auth.schemas import AdminOut
from app.core.errors import ProblemError
from app.core.security import hash_password

router = APIRouter(prefix="/v1/admin/users", tags=["admin-users"])

OwnerDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner))]


class AdminCreate(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    role: AdminRole
    password: str = Field(min_length=12, max_length=256)


class AdminUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    role: AdminRole | None = None
    is_active: bool | None = None
    reset_totp: bool = False


class AdminPage(BaseModel):
    items: list[AdminOut]
    next_cursor: str | None


def _snapshot(admin: AdminUser) -> dict[str, Any]:
    return {
        "email": admin.email,
        "name": admin.name,
        "role": admin.role.value,
        "is_active": admin.is_active,
        "totp_enabled": admin.totp_enabled_at is not None,
    }


@router.get("", response_model=AdminPage)
async def list_admins(
    _: OwnerDep,
    session: SessionDep,
    cursor: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> AdminPage:
    stmt = select(AdminUser).order_by(AdminUser.id).limit(limit + 1)
    if cursor is not None:
        stmt = stmt.where(AdminUser.id > cursor)
    rows = list((await session.execute(stmt)).scalars())
    next_cursor = str(rows[limit - 1].id) if len(rows) > limit else None
    return AdminPage(items=[service.to_out(a) for a in rows[:limit]], next_cursor=next_cursor)


@router.post("", response_model=AdminOut, status_code=201)
async def create_admin(body: AdminCreate, owner: OwnerDep, session: SessionDep, meta: MetaDep) -> AdminOut:
    if await service.get_by_email(session, body.email) is not None:
        raise ProblemError(409, "Conflict", "An admin with this email already exists.")
    admin = AdminUser(email=body.email, name=body.name, role=body.role, password_hash=hash_password(body.password))
    session.add(admin)
    await session.flush()
    audit.record(
        session,
        "admin.user_created",
        actor_admin_id=owner.id,
        entity_type="admin_user",
        entity_id=admin.id,
        after=_snapshot(admin),
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return service.to_out(admin)


async def _active_owner_count(session: SessionDep) -> int:
    stmt = (
        select(func.count())
        .select_from(AdminUser)
        .where(AdminUser.role == AdminRole.owner, AdminUser.is_active.is_(True))
    )
    return int((await session.execute(stmt)).scalar_one())


@router.patch("/{admin_id}", response_model=AdminOut)
async def update_admin(
    admin_id: uuid.UUID, body: AdminUpdate, owner: OwnerDep, session: SessionDep, meta: MetaDep
) -> AdminOut:
    admin = await session.get(AdminUser, admin_id, with_for_update=True)
    if admin is None:
        raise ProblemError(404, "Not found", "No admin with this id.")
    before = _snapshot(admin)

    removes_owner = admin.role == AdminRole.owner and (
        (body.role is not None and body.role != AdminRole.owner) or body.is_active is False
    )
    if removes_owner and await _active_owner_count(session) <= 1:
        raise ProblemError(409, "Conflict", "Runns must keep at least one active owner.")

    revoke = False
    if body.name is not None:
        admin.name = body.name
    if body.role is not None and body.role != admin.role:
        admin.role = body.role
        revoke = True
    if body.is_active is not None and body.is_active != admin.is_active:
        admin.is_active = body.is_active
        revoke = True
    if body.reset_totp:
        admin.totp_secret_enc = None
        admin.totp_enabled_at = None
        admin.totp_last_step = None
        revoke = True
    if revoke:
        admin.session_version += 1

    audit.record(
        session,
        "admin.totp_reset" if body.reset_totp else "admin.user_updated",
        actor_admin_id=owner.id,
        entity_type="admin_user",
        entity_id=admin.id,
        before=before,
        after=_snapshot(admin),
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return service.to_out(admin)
