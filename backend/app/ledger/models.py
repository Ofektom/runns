"""Double-entry ledger (CLAUDE.md rule 2) and nightly reconciliation.

There is no balance column anywhere: a balance is the SUM of an account's entries. Every
journal is balanced (Σ debit = Σ credit), enforced at commit by a deferred constraint trigger
created in migration 0012, and posted at most once per `idempotency_key` (rule 3).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

import app.orders.models  # noqa: F401  (foreign-key target: orders)
from app.core.db import Base
from app.core.ids import uuid7


class LedgerAccount(Base):
    """`code` is the account's name, e.g. `agent_float:{uuid}`; created on first use."""

    __tablename__ = "ledger_accounts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    code: Mapped[str] = mapped_column(String(120), unique=True)
    kind: Mapped[str] = mapped_column(String(16))  # asset | liability | revenue | expense
    owner_type: Mapped[str | None] = mapped_column(String(16))  # order | agent | rider | customer
    owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LedgerJournal(Base):
    __tablename__ = "ledger_journals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(32))
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), index=True
    )
    memo: Mapped[str | None] = mapped_column(Text)
    posted_by: Mapped[str] = mapped_column(String(64))
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint(
            "debit_kobo >= 0 AND credit_kobo >= 0 AND (debit_kobo = 0) <> (credit_kobo = 0)", name="one_side"
        ),
        Index("ix_ledger_entries_account_id", "account_id"),
        Index("ix_ledger_entries_journal_id", "journal_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ledger_journals.id", ondelete="RESTRICT")
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ledger_accounts.id", ondelete="RESTRICT")
    )
    debit_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    credit_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class ReconRun(Base):
    __tablename__ = "recon_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    day: Mapped[date] = mapped_column(Date, unique=True)
    status: Mapped[str] = mapped_column(String(16))  # running | clean | issues | failed
    checked: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    issues: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReconIssue(Base):
    __tablename__ = "recon_issues"
    __table_args__ = (Index("ix_recon_issues_status", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("recon_runs.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(40))
    ref: Mapped[str] = mapped_column(String(200))
    expected_kobo: Mapped[int | None] = mapped_column(BigInteger)
    actual_kobo: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), default="open", server_default="open")
    resolved_by: Mapped[str | None] = mapped_column(String(64))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
