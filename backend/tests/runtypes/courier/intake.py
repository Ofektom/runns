"""Test-only courier run: what a real courier type would store in `orders.details`."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.runtypes.base import Place


class CourierIntakeV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    pickup: Place
    dropoff: Place
    size: Literal["small", "medium", "large"]
    recipient_name: Annotated[str, Field(min_length=1, max_length=80)]
