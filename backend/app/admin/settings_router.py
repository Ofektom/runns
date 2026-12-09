"""Admin Settings screen API (Phase 4B, 0.1): every business setting, editable by owners.

Each edit is type-checked against the seeded default's type (number, true/false, text, list or
object), needs a reason, and is audited (`settings.updated`, before and after). Values never
include secrets: those live in the environment (CLAUDE.md rule 9).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.catalog import seed_data
from app.catalog.models import Setting
from app.core.config import get_settings
from app.core.errors import ProblemError

router = APIRouter(prefix="/v1/admin/settings", tags=["admin-settings"])

ViewerDep = Annotated[AdminUser, Depends(require_roles(*AdminRole))]
OwnerDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner))]

SettingType = Literal["number", "boolean", "text", "list", "object"]

_SEEDED: dict[str, tuple[Any, str]] = {key: (value, desc) for key, value, desc in seed_data.SETTINGS}


def type_of(value: Any) -> SettingType:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "list"
    return "object"


def check_value(key: str, current: Any, value: Any) -> None:
    """The new value must have the seeded type; numbers stay whole when the default is whole."""
    expected = type_of(_SEEDED[key][0] if key in _SEEDED else current)
    got = type_of(value)
    if got != expected:
        raise ProblemError(422, "Wrong type", f"{key} takes a {expected}, not a {got}.")
    if expected == "number":
        default = _SEEDED[key][0] if key in _SEEDED else current
        if isinstance(default, int) and not isinstance(value, int):
            raise ProblemError(422, "Wrong type", f"{key} takes a whole number.")
    if expected == "object" and isinstance(value, dict) and isinstance(current, dict):
        missing = sorted(set(current) - set(value))
        if missing:
            raise ProblemError(422, "Missing keys", f"{key} still needs: {', '.join(missing)}.")


class SettingOut(BaseModel):
    key: str
    value: Any
    type: SettingType
    description: str | None
    default: Any
    is_default: bool
    stored: bool
    updated_at: datetime | None
    updated_by: str | None


class SettingsPage(BaseModel):
    items: list[SettingOut]


class ConfigChecks(BaseModel):
    env_missing: list[str]
    settings_missing: list[str]


class SettingUpdate(BaseModel):
    value: Any
    reason: str = Field(min_length=3, max_length=500)


def _out(key: str, row: Setting | None) -> SettingOut:
    default, desc = _SEEDED.get(key, (None, None))
    value = row.value if row is not None else default
    return SettingOut(
        key=key,
        value=value,
        type=type_of(default if key in _SEEDED else value),
        description=(row.description if row is not None and row.description else desc),
        default=default,
        is_default=key in _SEEDED and value == default,
        stored=row is not None,
        updated_at=row.updated_at if row is not None else None,
        updated_by=row.updated_by if row is not None else None,
    )


@router.get("", response_model=SettingsPage)
async def list_settings(_: ViewerDep, session: SessionDep, q: str | None = None) -> SettingsPage:
    rows = {r.key: r for r in (await session.execute(select(Setting))).scalars()}
    keys = sorted(set(rows) | set(_SEEDED))
    if q:
        needle = q.strip().lower()

        def describe(k: str) -> str:
            row = rows.get(k)
            return str((row.description if row is not None else None) or _SEEDED.get(k, (None, ""))[1] or "")

        keys = [k for k in keys if needle in k.lower() or needle in describe(k).lower()]
    return SettingsPage(items=[_out(k, rows.get(k)) for k in keys])


@router.get("/checks", response_model=ConfigChecks)
async def config_checks(_: ViewerDep, session: SessionDep) -> ConfigChecks:
    """What the admin overview warns about: deploy env keys missing on the host (4B, 0.24) and
    seeded settings missing from the table (0.5)."""
    from app.core.health import missing_setting_keys

    return ConfigChecks(
        env_missing=get_settings().missing_deploy_env(), settings_missing=await missing_setting_keys(session)
    )


@router.patch("/{key}", response_model=SettingOut)
async def update_setting(
    key: str, body: SettingUpdate, owner: OwnerDep, session: SessionDep, meta: MetaDep
) -> SettingOut:
    row = await session.get(Setting, key, with_for_update=True)
    if row is None and key not in _SEEDED:
        raise ProblemError(404, "Not found", "No setting with this key.")
    current = row.value if row is not None else _SEEDED[key][0]
    check_value(key, current, body.value)
    if row is None:
        row = Setting(key=key, value=body.value, description=_SEEDED[key][1])
        session.add(row)
    else:
        row.value = body.value
    row.updated_by = str(owner.id)
    audit.record(
        session,
        "settings.updated",
        actor_admin_id=owner.id,
        entity_type="setting",
        entity_id=key,
        before={"value": current},
        after={"value": body.value, "reason": body.reason.strip()},
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    await session.refresh(row)
    return _out(key, row)
