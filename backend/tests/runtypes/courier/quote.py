"""Courier quote: a pickup fee from the type's own fee-rule code plus the delivery fee."""

from __future__ import annotations

from app.catalog.maps import GeoPoint
from app.runtypes.base import Measures, PricingContext, Quote, QuoteOption, Requirements

from .copy import COPY
from .intake import CourierIntakeV1

WEIGHT_G = {"small": 2_000, "medium": 8_000, "large": 20_000}
BICYCLE_MAX_M = 4_000


def requirements(intake: CourierIntakeV1, measures: Measures) -> Requirements:
    if intake.size == "small" and measures.distance_m <= BICYCLE_MAX_M:
        return Requirements(vehicles=("bicycle", "motorbike"), capabilities=("parcel",))
    return Requirements(vehicles=("motorbike",), capabilities=("parcel",), hidden={"bicycle": "too_far_or_big"})


def build_quote(intake: CourierIntakeV1, ctx: PricingContext) -> Quote:
    a = GeoPoint(intake.pickup.lat, intake.pickup.lng)
    b = GeoPoint(intake.dropoff.lat, intake.dropoff.lng)
    measures = Measures(distance_m=ctx.maps.distance_m(a, b), weight_g=WEIGHT_G[intake.size])
    pickup = ctx.rules.bands("courier.pickup_fee").amount_for(measures.weight_g)
    options = tuple(
        QuoteOption(
            vehicle=v,
            label=COPY.vehicles[v],
            shopping_fee_kobo=pickup,
            delivery_fee_kobo=ctx.rules.bands(f"delivery_fee.{v}").amount_for(measures.distance_m),
        )
        for v in requirements(intake, measures).vehicles
    )
    return Quote(lines=(), measures=measures, options=options, basket_kobo=0)
