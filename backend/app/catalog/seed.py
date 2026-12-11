"""Idempotent seed: settings, fee rules, markets, zones and the owner admin.

Running it again never overwrites values an admin has since changed: settings are
inserted only when the key is missing, and a fee rule only when no version of it exists.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from geoalchemy2 import WKTElement
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.auth import service as auth_service
from app.auth import totp
from app.catalog import seed_data
from app.catalog.fee_rules import validate_rule
from app.catalog.models import FeeRule, Market, Setting, Zone
from app.core.config import Settings
from app.core.security import encrypt_field, hash_password

SEED_ACTOR = "system:seed"


@dataclass
class SeedReport:
    settings_added: int = 0
    fee_rules_added: int = 0
    markets_added: int = 0
    zones_added: int = 0
    sample_items_added: int = 0
    sample_agents_added: int = 0
    owner_created: bool = False
    owner_email: str | None = None
    otpauth_uri: str | None = None
    totp_secret: str | None = None
    notes: list[str] = field(default_factory=list)


async def _seed_settings(session: AsyncSession, report: SeedReport) -> None:
    stmt = (
        pg_insert(Setting)
        .values(
            [
                {"key": key, "value": value, "description": description, "updated_by": SEED_ACTOR}
                for key, value, description in seed_data.SETTINGS
            ]
        )
        .on_conflict_do_nothing(index_elements=["key"])
        .returning(Setting.key)
    )
    report.settings_added = len((await session.execute(stmt)).all())


async def seed_missing_settings(session: AsyncSession) -> int:
    """Add seeded settings missing from the table and commit; existing values are untouched."""
    report = SeedReport()
    await _seed_settings(session, report)
    await session.commit()
    return report.settings_added


async def _seed_geography(session: AsyncSession, report: SeedReport) -> dict[str, Zone]:
    zones: dict[str, Zone] = {}
    for z in seed_data.ZONES:
        zone = (await session.execute(select(Zone).where(Zone.slug == z["slug"]))).scalar_one_or_none()
        if zone is None:
            zone = Zone(
                slug=z["slug"], name=z["name"], area=WKTElement(z["wkt"], srid=4326), notes=seed_data.PLACEHOLDER_NOTE
            )
            session.add(zone)
            report.zones_added += 1
        zones[z["slug"]] = zone
    for m in seed_data.MARKETS:
        exists = (await session.execute(select(Market.id).where(Market.slug == m["slug"]))).scalar_one_or_none()
        if exists is None:
            session.add(
                Market(
                    slug=m["slug"],
                    name=m["name"],
                    community=m["community"],
                    proper_name=m.get("proper_name"),
                    geofence=WKTElement(m["wkt"], srid=4326),
                    point=WKTElement(f"POINT({m['lng']} {m['lat']})", srid=4326),
                    source="seed",
                    status="active",
                    is_active=True,
                    verified_by="seed",
                    verified_at=func.now(),
                    notes=seed_data.PLACEHOLDER_NOTE,
                )
            )
            report.markets_added += 1
    await session.flush()
    return zones


async def _seed_fee_rules(session: AsyncSession, zones: dict[str, Zone], report: SeedReport) -> None:
    for code, zone_slug, rule in seed_data.FEE_RULES:
        zone_id = zones[zone_slug].id if zone_slug else None
        stmt = select(FeeRule.id).where(FeeRule.code == code).limit(1)
        stmt = stmt.where(FeeRule.zone_id == zone_id) if zone_id else stmt.where(FeeRule.zone_id.is_(None))
        if (await session.execute(stmt)).scalar_one_or_none() is not None:
            continue
        session.add(
            FeeRule(code=code, version=1, zone_id=zone_id, rule=validate_rule(code, rule), created_by=SEED_ACTOR)
        )
        report.fee_rules_added += 1


async def _seed_owner(session: AsyncSession, settings: Settings, report: SeedReport) -> None:
    if not settings.owner_email:
        report.notes.append("OWNER_EMAIL is not set: no owner admin created.")
        return
    report.owner_email = settings.owner_email
    if await auth_service.get_by_email(session, settings.owner_email) is not None:
        return
    if settings.owner_password is None or len(settings.owner_password.get_secret_value()) < 12:
        raise SystemExit("OWNER_PASSWORD must be set (at least 12 characters) to create the owner admin.")
    secret = totp.new_secret()
    owner = AdminUser(
        email=settings.owner_email,
        name=settings.owner_name,
        role=AdminRole.owner,
        password_hash=hash_password(settings.owner_password.get_secret_value()),
        totp_secret_enc=encrypt_field(secret, settings),
    )
    session.add(owner)
    await session.flush()
    audit.record(
        session,
        "admin.user_created",
        actor_label=SEED_ACTOR,
        entity_type="admin_user",
        entity_id=owner.id,
        after={"email": owner.email, "role": owner.role.value},
    )
    report.owner_created = True
    report.otpauth_uri = totp.provisioning_uri(secret, owner.email)
    report.totp_secret = secret


async def _seed_sample_agents(session: AsyncSession, report: SeedReport) -> None:
    """Two [SAMPLE] agents (T0 and T1) so tranches, wallets and payouts have an owner before
    Phase 4 onboards real ones. They have no bank account, so nothing is ever sent to them."""
    from app.agents.models import Agent

    for name, tier, mode in seed_data.SAMPLE_AGENTS:
        known = await session.execute(select(Agent.id).where(Agent.display_name == name, Agent.is_sample.is_(True)))
        if known.first() is None:
            session.add(Agent(display_name=name, tier=tier, transport_mode=mode, channel="pwa", is_sample=True))
            report.sample_agents_added += 1
    await session.flush()


async def run_seed(session: AsyncSession, settings: Settings) -> SeedReport:
    report = SeedReport()
    await _seed_settings(session, report)
    zones = await _seed_geography(session, report)
    await _seed_fee_rules(session, zones, report)
    await _seed_owner(session, settings, report)
    await _seed_sample_agents(session, report)
    await session.commit()
    from app.catalog.price_import import seed_samples

    samples = await seed_samples(session)
    report.sample_items_added = samples.items_added
    return report
