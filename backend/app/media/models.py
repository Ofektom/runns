"""The `media` table: exactly the StoredMedia fields (CLAUDE.md rule 10: no URLs)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import uuid7
from app.media.store import MediaKind, StoredMedia


class MediaRecord(Base):
    __tablename__ = "media"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    kind: Mapped[str] = mapped_column(String(32))
    public_id: Mapped[str] = mapped_column(String(255), unique=True)
    resource_type: Mapped[str] = mapped_column(String(16))
    delivery_type: Mapped[str] = mapped_column(String(16))
    format: Mapped[str] = mapped_column(String(16))
    bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    version: Mapped[int | None] = mapped_column(BigInteger)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @classmethod
    def from_stored(cls, media: StoredMedia) -> MediaRecord:
        return cls(**media.to_record())

    def to_stored(self) -> StoredMedia:
        return StoredMedia(
            kind=MediaKind(self.kind),
            public_id=self.public_id,
            resource_type=self.resource_type,  # type: ignore[arg-type]
            delivery_type=self.delivery_type,  # type: ignore[arg-type]
            format=self.format,
            bytes=self.bytes,
            sha256=self.sha256,
            version=self.version,
            width=self.width,
            height=self.height,
            duration=self.duration,
        )
