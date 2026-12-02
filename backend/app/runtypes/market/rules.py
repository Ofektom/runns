"""Market run rules: vehicle classes by distance and weight, earners, legs."""

from __future__ import annotations

from typing import Any

from app.catalog.config_store import SettingsView
from app.runtypes.base import LegSpec, Measures, Requirements

# Offered in this order; settings `market.vehicle_rules` may limit any class by distance and weight.
VEHICLES: tuple[str, ...] = ("bicycle", "walker", "motorbike")
# Walker is priced for two earners, the worst case: the walker may hand delivery to a rider.
EARNERS: dict[str, int] = {"bicycle": 1, "walker": 2, "motorbike": 1}

# The walker's delivery leg has no fixed vehicle. At hand-off (Phase 4) it becomes either the
# walker on any transport (keke, bus, taxi, own bike) with Trip mode on, or a registered
# Runns rider. Either way the walker stays answerable and the customer's PIN closes the order.
OPEN_DELIVERY = "open"


def requirements(measures: Measures, settings: SettingsView) -> Requirements:
    limits: dict[str, dict[str, Any]] = settings.get("market.vehicle_rules")
    allowed: list[str] = []
    hidden: dict[str, str] = {}
    for vehicle in VEHICLES:
        limit = limits.get(vehicle, {})
        max_distance = limit.get("max_distance_m")
        max_weight = limit.get("max_weight_g")
        if max_distance is not None and measures.distance_m > max_distance:
            hidden[vehicle] = "hidden_distance"
        elif max_weight is not None and measures.weight_g > max_weight:
            hidden[vehicle] = "hidden_weight"
        else:
            allowed.append(vehicle)
    return Requirements(vehicles=tuple(allowed), capabilities=("market_shopping",), hidden=hidden)


def legs(vehicle: str) -> list[LegSpec]:
    if vehicle == "walker":
        return [LegSpec(1, "shop", "foot"), LegSpec(2, "deliver", OPEN_DELIVERY)]
    if vehicle not in EARNERS:
        raise ValueError(f"unknown market vehicle class {vehicle}")
    return [LegSpec(1, "shop_deliver", vehicle)]
