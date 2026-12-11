"""Seed values from docs/system-design.md section 2 and the PRD fee section.

Money is integer kobo (₦1 = 100 kobo); rates are basis points (1% = 100 bp).
Geofences are placeholders until the real market boundaries are surveyed.
"""

from __future__ import annotations

from typing import Any

SETTINGS: list[tuple[str, Any, str]] = [
    ("pricing.target_margin_kobo", 20_000, "Target Runns profit per order after every cost (₦200)"),
    ("pricing.service_fee_rounding_kobo", 1_000, "Service fee rounds to the nearest ₦10, half up"),
    ("pricing.commission_bp", 1_500, "Runns commission on shopping + delivery fees (15%)"),
    ("pricing.customer_messages_per_order", 6, "Customer WhatsApp messages priced into each order"),
    ("pricing.message_cost_kobo", 1_400, "Cost of one billable WhatsApp message (~₦14)"),
    (
        "pricing.include_message_cost_in_free_tier",
        True,
        "Keep charging message cost while the 1,000 free messages last (builds the float)",
    ),
    ("pricing.ai_cost_kobo", 3_000, "AI list-parsing cost per order (₦30)"),
    ("pricing.payout_share_kobo", 1_000, "Share of the daily batched payout cost per order (~₦10)"),
    ("orders.min_basket_kobo", 500_000, "Minimum basket value (₦5,000)"),
    (
        "escrow.tranche_cap_kobo",
        {"T0": 1_000_000, "T1": 2_500_000, "T2": 6_000_000},
        "Tranche cap per agent tier (₦10,000 / ₦25,000 / ₦60,000)",
    ),
    (
        "escrow.dispatch_cap_multiplier",
        2,
        "A basket larger than this × an agent's tranche cap goes to a higher tier",
    ),
    # ---- Phase 2: ordering core ----
    ("run_types.enabled", ["market"], "Order types customers can use"),
    (
        "run_types.coming_soon",
        [
            {"key": "courier", "name": "Send a package", "description": "Pick up and drop off across Uyo"},
            {"key": "errands", "name": "Other errands", "description": "Pharmacy, supermarket and more"},
        ],
        "Order types shown as 'Coming soon' in the app",
    ),
    (
        "market.vehicle_rules",
        {"bicycle": {"max_distance_m": 10_000, "max_weight_g": 15_000}},
        "Bicycle only within these limits; walker and motorbike are always offered",
    ),
    ("geo.road_factor_bp", 13_000, "Road distance ≈ straight line × 1.3 (basis points)"),
    ("orders.quote_ttl_minutes", 30, "A quote expires after this many minutes"),
    ("orders.payment_window_minutes", 30, "An order awaiting payment expires after this many minutes"),
    ("orders.history_limit", 20, "Your orders: how many of a phone's orders are listed, newest first"),
    ("orders.history_days", 90, "Your orders: list orders from this many days back"),
    (
        "orders.slots",
        [
            {"key": "morning", "label": "Tomorrow morning", "deliver_by": "13:00"},
            {"key": "afternoon", "label": "Tomorrow afternoon", "deliver_by": "17:00"},
            {"key": "evening", "label": "Tomorrow evening", "deliver_by": "20:00"},
        ],
        "Next-day delivery slots (Africa/Lagos)",
    ),
    ("orders.next_day_cutoff", "21:00", "Order by this time (Africa/Lagos) for delivery tomorrow"),
    (
        "orders.same_day_enabled",
        True,
        "Same-day master switch: 'as soon as possible' and later-today slots (the float check also applies)",
    ),
    ("orders.now_hours", {"open": "07:00", "close": "17:00"}, "Hours when 'as soon as possible' can be ordered"),
    ("orders.book_ahead_lead_minutes", 120, "A later-today slot must be at least this far away to be booked"),
    ("orders.unpriced_item_weight_g", 1_000, "Weight assumed for an item not in the price index"),
    ("orders.max_items", 40, "Most items on one order"),
    ("pricing.type_b_buffer_bp", 1_000, "Buffer on Type B index prices (10%)"),
    ("pricing.type_b_round_kobo", 10_000, "Type B estimates round to the nearest ₦100"),
    ("pricing.index_window_days", 14, "Quotes use the median of price observations from this many days"),
    ("pricing.sms_cost_kobo", 1_500, "Cost of one SMS (placeholder until the provider's rate card)"),
    ("pricing.web.otp_sms_per_order", 1, "SMS codes priced into each web order"),
    ("pricing.web.sms_fallbacks_per_order", 1, "SMS notification fallbacks expected per web order (Phase 4)"),
    ("pricing.web.agent_relays_per_order", 2, "Batched chat relays to WhatsApp-mode agents per web order (Phase 4)"),
    ("conversation.ack_after_seconds", 25, "Send one 'working on it' message if parsing takes longer"),
    ("conversation.pin_wait_seconds", 45, "Wait this long for a location pin after a list before asking for one"),
    ("conversation.redirect_every_minutes", 10, "At most one off-topic redirect per phone in this time"),
    ("wa.inbound_per_minute", 20, "Inbound WhatsApp messages processed per phone per minute"),
    ("otp.ttl_seconds", 300, "SMS codes expire after 5 minutes"),
    ("otp.max_attempts", 5, "Wrong tries allowed per code"),
    ("otp.resend_seconds", 60, "Wait before another code can be sent"),
    ("otp.max_per_phone_15m", 3, "Codes sent to one phone per 15 minutes"),
    ("otp.max_per_phone_day", 10, "Codes sent to one phone per day"),
    ("otp.max_per_ip_hour", 10, "Codes requested from one IP address per hour"),
    ("public.max_quotes_per_ip_hour", 30, "Web quotes and parses from one IP address per hour"),
    ("public.max_place_searches_per_ip_hour", 120, "Place searches from one IP address per hour"),
    ("speech.max_seconds", 120, "Longest voice note accepted"),
    ("speech.min_confidence_bp", 6_000, "Lowest transcript confidence accepted (60%)"),
    ("speech.min_language_confidence_bp", 7_000, "Lowest English-detection confidence accepted (70%)"),
    ("parser.match_threshold", 85, "Fuzzy-match score (0-100) needed to accept an item name"),
    (
        "catalog.default_city",
        "uyo",
        "City whose market units (cup, custard bucket, heap) apply when no market is known yet",
    ),
    (
        "ai.prices",
        {
            "groq": {"input_usd_per_mtok": "0", "output_usd_per_mtok": "0", "usd_per_minute": "0"},
            "cloudflare": {"input_usd_per_mtok": "0", "output_usd_per_mtok": "0", "usd_per_minute": "0"},
            "gemini": {"input_usd_per_mtok": "0", "output_usd_per_mtok": "0"},
        },
        "Provider prices used to log AI cost per order (free tiers: 0; founder, 10 Dec 2026)",
    ),
    ("ai.cooldown_seconds", 300, "A provider that hit its free limit (429) is skipped this long"),
    ("ai.order_target_kobo", 1_500, "Target AI cost per order (₦15), shown on admin AI usage"),
    ("ai.order_budget_kobo", 2_500, "AI cost cap per order (₦25), shown on admin AI usage"),
    ("ai.stats_keep_days", 90, "Days of list_parses rows kept for the AI usage page"),
    (
        "ai.cloudflare_neurons",
        {
            "daily_free": 10_000,
            "models": {
                "@cf/meta/llama-3.3-70b-instruct-fp8-fast": {"input_per_mtok": 26_668, "output_per_mtok": 204_805},
                "@cf/meta/llama-4-scout-17b-16e-instruct": {"input_per_mtok": 24_545, "output_per_mtok": 77_273},
                "@cf/openai/whisper-large-v3-turbo": {"per_audio_minute": 46.63},
            },
        },
        "Cloudflare Workers AI neurons per model (pricing page, 11 Dec 2026), to estimate today's use",
    ),
    ("fx.ngn_per_usd", 1_450, "Naira per US dollar for cost logging"),
    ("privacy.policy_version", "2026-12-draft", "Version of the privacy notice customers agree to"),
    ("features.order_live_purchases", False, "Order page: live purchases and approvals (Phase 4)"),
    ("features.order_chat", True, "Order page: chat (with Runns support until agents join in Phase 4)"),
    ("features.order_live_map", False, "Order page: live map (Phase 4)"),
    # ---- Phase 2.1: customer app ----
    ("markets.default_radius_m", 150, "Radius of a market's circle when none is surveyed"),
    ("markets.dwell_minutes", 5, "An agent staying this long outside every active market suggests a new market"),
    ("markets.dwell_radius_m", 75, "How far apart the fixes of one dwell may be"),
    ("markets.google_lookup_interval_minutes", 15, "At most one Google place lookup per agent in this time"),
    (
        "agents.max_km",
        {"walker": 5, "bicycle": 10, "motorbike": None},
        "Agents farther than this (road km, agent to the named place, if any, to the delivery) are never "
        "offered; motorbike null: anywhere in the delivery's zone",
    ),
    (
        "agents.walker_stretch_km",
        10,
        "With no walker in its limit and no bicycle or motorbike free, a walker this far may go if the customer agrees",
    ),
    ("agents.rematch_distance_m", 1_000, "Moving the delivery pin farther than this matches agents again"),
    ("agents.max_cards", 5, "Agents shown besides Best match"),
    ("agents.pick_timeout_seconds", 90, "A chosen agent who does not accept in time falls back to Best match"),
    # Phase 4A: agents in the app
    ("agents.session_days", 30, "An agent stays signed in this many days"),
    (
        "agents.online_max_accuracy_m",
        200,
        "Going online needs a fix at least this accurate (rough is fine; check-in and arrival use 50 m)",
    ),
    ("agents.location_seconds", 15, "While online with the app open, the agent's location is sent this often"),
    ("agents.location_seconds_on_order", 10, "During an order, the agent's location is sent this often"),
    ("agents.location_fresh_seconds", 120, "Accepting an offer needs a location this fresh (else the app sends one)"),
    (
        "agents.offer_fresh_seconds",
        600,
        "Online agents whose last location is up to this old are still found for orders (a locked phone goes quiet)",
    ),
    ("agents.offline_after_seconds", 600, "An online agent with no location for this long is set offline"),
    ("agents.assigned_stale_seconds", 300, "Before shopping, an agent silent this long loses the order to the next"),
    ("location.sample_seconds", 30, "During an order, keep one breadcrumb per this many seconds"),
    ("location.retention_days", 30, "Location history is deleted after this many days"),
    ("tracking.stale_seconds", 60, "The customer sees 'last seen N min ago' once the position is this old"),
    ("dispatch.max_offers", 5, "Offers per order before Runns refunds it (no agent was free)"),
    ("dispatch.scheduled_lead_minutes", 60, "Book-ahead orders are offered this long before the slot opens"),
    ("dispatch.min_agents_for_booking", 1, "Book ahead needs this many active agents in range"),
    ("delivery.arrive_radius_m", 150, "The agent can mark Arrived within this distance of the pin"),
    ("delivery.pin_reveal_m", 300, "The customer sees the PIN once the agent is this close (or arrived)"),
    ("delivery.pin_max_attempts", 5, "Wrong PIN tries before the PIN locks and ops are alerted"),
    ("delivery.wait_minutes", 10, "Can't deliver is offered after waiting this long at the gate"),
    ("delivery.late_minutes", 30, "Alert ops when the agent hasn't arrived this long after the ETA"),
    ("kyc.provider", "manual", "ID checks: manual (an admin compares the selfie and the NIN document)"),
    ("kyc.name_match_min_bp", 8_500, "Bank account name must match the NIN name this well (85%) or go to review"),
    ("kyc.retention_days_rejected", 90, "KYC details of rejected applicants are deleted after this many days"),
    ("kyc.retention_days_after_exit", 1_825, "KYC details are deleted this many days after an agent leaves (5 years)"),
    ("kyc.consent_version", "2026-12", "Version of the agent privacy notice agreed at sign-up"),
    ("notify.sms_after_seconds", 120, "A customer notice still unread after this long goes by SMS"),
    ("notify.max_sms_per_order", 2, "Most SMS sent to a customer per order"),
    (
        # SMS costs money: only money and must-not-miss alerts (founder, 10 Dec 2026). Offers and
        # order progress reach agents and customers by push and in the app (WhatsApp in Part D).
        "notify.sms_kinds",
        ["refund_sent", "no_agent", "approval_needed", "approved", "rejected", "dispute_decided"],
        "Notices that may fall back to SMS (sign-in codes always go by SMS)",
    ),
    ("tiers.T1_orders", 15, "Completed orders shown as the road to T1"),
    ("tiers.T2_orders", 60, "Completed orders shown as the road to T2"),
    (
        "chat.agent_quick_replies",
        ["Is a substitute okay?", "Price has gone up", "On my way"],
        "Quick replies in the agent's chat",
    ),
    ("popular.radius_m", 3_000, "Popular items come from markets within this distance of the delivery spot"),
    ("popular.count", 5, "Popular item chips shown"),
    ("quote.min_market_observations", 3, "Recent prices a market needs before its own medians are used"),
    ("eta.speed_kmh", {"walker": 12, "bicycle": 14, "motorbike": 25}, "Travel speed used for ETAs"),
    ("eta.shopping_minutes_base", 20, "Shopping time added to every ETA"),
    ("float.safety_margin_kobo", 2_000_000, "Balance kept back before same-day delivery is offered (₦20,000)"),
    ("approvals.ttl_minutes", 10, "The customer has this long to approve a change; then the item is skipped"),
    ("approvals.auto_tolerance_bp", 500, "Price or quantity changes up to this share of the item are auto-approved"),
    ("approvals.auto_tolerance_cap_kobo", 20_000, "...and never more than this amount (₦200)"),
    (
        "fraud.max_speed_kmh",
        {"walker": 15, "bicycle": 30, "motorbike": 70},
        "Faster than this between two purchases raises a flag",
    ),
    ("fraud.max_accuracy_m", 50, "GPS fixes less accurate than this are ignored by checks"),
    ("parse.image_max_edge_px", 1_568, "List photos are downscaled to this long edge before reading"),
    ("parse.pdf_max_pages", 3, "Pages of a PDF list that are read"),
    ("parse.image_min_confidence_bp", 6_000, "Below this reading confidence the customer is asked to retake (60%)"),
    ("parse.max_upload_bytes", 10_485_760, "Largest photo, PDF or voice file accepted (10 MB)"),
    ("voice.note_max_seconds", 60, "Longest note for the agent"),
    ("voice.chat_max_seconds", 60, "Longest chat voice message"),
    ("tracking.poll_seconds", 10, "How often the tracking page refreshes"),
    ("chat.poll_seconds", 10, "How often the chat refreshes"),
    ("chat.max_messages_per_ip_hour", 120, "Chat messages and uploads from one IP address per hour"),
    ("chat.retention_days", 180, "Chat originals, photos and voice kept as dispute evidence"),
    ("customers.max_saved_places", 10, "Saved delivery spots per customer"),
    ("site.fees_may_change", True, "Show 'Fees may change before launch' on the pricing page"),
    # ---- Phase 2.2: maps ----
    ("maps.provider", "osm", "Location screen map and search: osm (OpenFreeMap + our list) or google"),
    ("maps.tracking_provider", "osm", "Tracking and live maps: osm (OpenFreeMap) or google"),
    ("maps.search_bias_m", 15_000, "Search prefers places within this distance of the pin or the device"),
    ("maps.search_debounce_ms", 400, "Wait after the last keystroke before searching"),
    ("maps.search_min_chars", 3, "Characters needed before searching"),
    ("maps.road_snap_m", 150, "The street line uses the nearest named road within this distance"),
    ("maps.street_step_m", 500, "Look the street line up again after the agent moves this far"),
    ("maps.street_arrive_m", 300, "One more street lookup when the agent is this close to the gate"),
    ("maps.street_min_seconds", 120, "At most one street lookup per order in this time"),
    (
        "maps.daily_caps",
        {"dynamic_maps": 1_000, "geocoding": 1_000, "autocomplete": 2_000, "place_details": 1_000},
        "Google calls a day before the app falls back to OpenStreetMap (mirror the console quotas)",
    ),
    ("orders.landmark_min_chars", 5, "Landmark needed on the web location screen"),
    ("pricing.maps_cost_kobo", 0, "Map cost per order passed into the service fee"),
    ("telemetry.max_per_ip_hour", 600, "Map usage and error reports from one IP address per hour"),
    ("features.order_live_gps", False, "Tracking: live agent position (Phase 4)"),
    ("features.order_real_agents", False, "Matching: real agents instead of samples (Phase 4)"),
    ("features.order_agent_approvals", False, "Agents can raise approvals (Phase 4)"),
    # ---- Phase 3: money ----
    ("payments.verify_after_seconds", 20, "The order page asks Paystack directly if no webhook arrived by then"),
    ("payments.checkout_channels", ["card", "bank_transfer", "ussd"], "Ways to pay offered in Paystack Checkout"),
    ("features.whatsapp_dva", False, "WhatsApp customers pay into their own Runns bank account (DVA)"),
    (
        "paystack.webhook_ips",
        [],
        "Accept Paystack webhooks only from these IPs (empty: any IP, signature still checked)",
    ),
    # Phase 4A: customer cancellation by stage (an order status name each)
    ("cancel.free_until", "funded", "Cancelling is free (full refund) up to this order status"),
    ("cancel.keep_collection_fee_from", "agent_assigned", "From this status a cancel keeps the payment fee"),
    ("cancel.self_cancel_until", "agent_assigned", "Customers can cancel themselves up to this status"),
    ("escrow.m1_max_accuracy_m", 50, "Arrived at the customer needs GPS at least this accurate"),
    ("escrow.m1_selfie_max_age_s", 120, "Market check-in selfie must be this fresh"),
    ("escrow.m2_proof_bp", 9_000, "The next tranche needs proof for this share of the money released so far (90%)"),
    ("escrow.m2_price_pause_bp", 2_000, "An item this far above its weekly median pauses the next tranche (20%)"),
    ("transfers.max_attempts", 3, "Tries for one transfer before an alert"),
    ("transfers.retry_backoff_s", [60, 300, 1_800], "Wait before each retry of a failed transfer"),
    ("payouts.batch_time", "18:00", "Daily payout batch (Lagos time)"),
    ("payouts.require_approval", True, "The daily payout batch waits for owner or finance approval"),
    ("payouts.reserve_bp", 1_000, "Trust reserve kept back from each payout (10%)"),
    ("payouts.reserve_target_kobo", 500_000, "Stop keeping a reserve once it reaches this (₦5,000)"),
    ("payouts.instant_fee_passthrough", True, "An instant withdrawal pays its own transfer fee"),
    ("refunds.default", "refund", "Money back goes to the payer (refund) or to Runns credit (credit)"),
    ("refunds.credit_enabled", False, "Offer Runns credit instead of a refund"),
    ("refunds.max_account_checks_per_ip_hour", 10, "Refund bank-account lookups from one IP address per hour"),
    ("refunds.auto_max_kobo", 2_000_000, "Change refunds up to this are sent without approval (₦20,000)"),
    (
        "refunds.window_days",
        {"card": 365, "bank_transfer": 30, "ussd": 30},
        "Paystack refunds only within these days of the payment; older ones are sent by transfer",
    ),
    ("float.balance_cache_seconds", 60, "Read the Paystack balance at most once in this time"),
    ("float.balance_stale_seconds", 300, "Use a cached balance this old when Paystack can't be reached; then 0"),
    ("recon.time", "02:00", "Nightly reconciliation of the previous day (Lagos time)"),
    ("recon.settle_sla_hours", 48, "A completed order not settled after this many hours is an issue"),
    ("ledger.settle_waits_for_payout", False, "Settled also waits for the agent's payout transfer"),
    # ---- Phase 3: admin places ----
    ("places.max_gps_accuracy_m", 30, "Road points from phone GPS must be at least this accurate"),
    ("places.max_points", 50, "Most points in one road line"),
    ("places.duplicate_similarity", 0.5, "Names this similar (0 to 1) near each other may be the same place"),
    ("places.duplicate_distance_m", 200, "How near a similar name must be to warn"),
    # ---- Phase 4B: fixes from the 4A staging run ----
    (
        "float.test_mode_balance_kobo",
        100_000_000,
        "With Paystack test keys only: the balance the same-day check uses (test mode never credits one)",
    ),
    ("purchases.min_sane_bp", 2_500, "A unit price under this share of the index price asks the agent to check (25%)"),
    ("purchases.max_sane_bp", 40_000, "A unit price over this share of the index price asks the agent to check (400%)"),
    ("purchases.max_qty_factor", 5, "A quantity over this many times what the limit buys asks the agent to check"),
    ("delivery.pin_fix_fresh_seconds", 120, "The PIN shows only while the agent's location is this fresh"),
    (
        "delivery.start_within_minutes",
        60,
        "After shopping, the delivery starts within this (As soon as possible)",
    ),
    (
        "coverage.cities",
        [{"slug": "uyo", "name": "Uyo", "state": "Akwa Ibom", "status": "live"}],
        "Cities Runns covers (status live or soon), shown on the website",
    ),
    ("support.phone_display", "", "Ops phone number shown to agents waiting for review"),
    # ---- Phase 4B: riders and hand-offs ----
    ("dispatch.split_walker_radius_m", 1_500, "Split: a walker this near the named place or the delivery"),
    ("dispatch.rider_offer_seconds", 90, "A delivery offer to a rider lasts this long"),
    ("handoff.code_max_tries", 5, "Wrong hand-off codes before the code locks and ops are alerted"),
    ("handoff.landmark_radius_m", 1_000, "The suggested meeting point is the nearest landmark within this"),
    ("checkin.slack_km", 2, "Check-in is refused this far past the vehicle's limit from the delivery"),
    ("checkin.place_radius_m", 300, "Check-in or a purchase this close to the customer's named place counts as there"),
    ("checkin.known_place_radius_m", 100, "Within this of a landmark, a check-in or purchase is labelled with it"),
    ("trip.moving_seconds", 10, "Trip mode sends the position this often while moving"),
    ("trip.still_seconds", 30, "Trip mode sends the position this often while standing still"),
    (
        "fees.delivery_leg_share_bp",
        {"bicycle": 10_000, "motorbike": 10_000, "walker": 10_000},
        "Share of the delivery fee paid to the rider on a split order (the rest to the shopper)",
    ),
    # ---- Phase 4B: disputes ----
    (
        "disputes.recovery_share_bp",
        5_000,
        "Share of an agent's earnings on each order kept towards what they owe Runns (basis points)",
    ),
    ("disputes.reply_minutes", 10, "Agents have this long to give their side"),
    ("disputes.sla_minutes", 30, "Ops decide within this (counted inside dispute hours)"),
    ("disputes.hours", "07:00-19:00", "Hours ops review disputes (Lagos time)"),
    ("disputes.suspend_after", {"count": 3, "days": 30}, "Upheld at-fault disputes that suspend an agent"),
    (
        "disputes.customer_card_only_after",
        {"count": 3, "days": 90},
        "Rejected disputes after which a customer can only pay by card",
    ),
    # ---- Phase 4B: WhatsApp agent mode ----
    ("whatsapp.agent_reply_cost_kobo", 1_400, "Each Runns reply to a WhatsApp-mode agent, taken from their payout"),
    ("whatsapp.agent_replies_target", 8, "Most Runns replies to a WhatsApp-mode agent per order"),
    ("whatsapp.ack_batch_seconds", 60, "Item photos within this time get one acknowledgement"),
    ("whatsapp.m1_window_minutes", 10, "Check-in pin and code selfie must come within this time"),
    ("whatsapp.code_min_confidence_pct", 80, "Proof codes read from photos below this confidence go to ops"),
    ("whatsapp.agent_job_template", "agent_new_job", "Template for offers when the agent's 24-hour window is closed"),
    ("whatsapp.brand_name", "Runns by Kopkad", "Brand in templates that name it, always as a variable"),
    ("features.order_split_legs", False, "Riders and hand-offs: split shopping and delivery (Phase 4B)"),
    ("features.disputes", False, "Customers can report a problem with an item (Phase 4B)"),
    ("features.agent_whatsapp_mode", False, "Agents can take orders in WhatsApp (Phase 4B)"),
    ("features.start_delivery_handshake", False, "Done shopping waits for Start delivery (Phase 4B, decision 10)"),
]

# (code, zone_slug or None, rule)
# Delivery fees start from what a dispatch rider charges in Uyo (₦500–₦2,000 by distance for a
# plain drop, ₦3,000+ express; a Runns rider also rides to the market and waits while it is
# shopped), so motorbike is the base. Bicycle is 25% less and walker 50% less, so the cheaper
# options are worth choosing (founder, 2026-12-04). Rounded to the nearest ₦50. Bicycle covers
# trips up to 10 km (market.vehicle_rules).
DELIVERY_DISTANCE_EDGES_M = (2_000, 4_000, 7_000)
MOTORBIKE_DELIVERY_KOBO = (150_000, 200_000, 250_000, 300_000)
DELIVERY_DISCOUNT_BP = {"motorbike": 0, "bicycle": 2_500, "walker": 5_000}
DELIVERY_ROUNDING_KOBO = 5_000


def _delivery_bands(vehicle: str) -> list[dict[str, Any]]:
    edges = (0, *DELIVERY_DISTANCE_EDGES_M, None)
    keep = 10_000 - DELIVERY_DISCOUNT_BP[vehicle]
    bands = []
    for i, base in enumerate(MOTORBIKE_DELIVERY_KOBO):
        raw = base * keep // 10_000
        amount = (raw + DELIVERY_ROUNDING_KOBO // 2) // DELIVERY_ROUNDING_KOBO * DELIVERY_ROUNDING_KOBO
        bands.append({"min": edges[i], "max": edges[i + 1], "amount_kobo": amount})
    return bands


WALKER_DELIVERY_BANDS = _delivery_bands("walker")
BICYCLE_DELIVERY_BANDS = _delivery_bands("bicycle")
MOTORBIKE_DELIVERY_BANDS = _delivery_bands("motorbike")

FEE_RULES: list[tuple[str, str | None, dict[str, Any]]] = [
    # Before Phase 3 (read only, for old quotes). New quotes use the fee for their payment channel.
    ("collection_fee", None, {"kind": "percent_cap", "rate_bp": 100, "cap_kobo": 30_000}),
    (
        # Paystack Checkout (web): 1.5% + ₦100, the ₦100 waived under ₦2,500, capped at ₦2,000.
        # vat_bp stays 0 until the first fee line or invoice shows VAT (spec phase 3 Q1).
        "collection_fee.web_checkout",
        None,
        {
            "kind": "percent_flat_cap",
            "rate_bp": 150,
            "flat_kobo": 10_000,
            "flat_waived_below_kobo": 250_000,
            "cap_kobo": 200_000,
            "vat_bp": 0,
        },
    ),
    # Paystack dedicated virtual account (WhatsApp): 1%, capped at ₦300.
    ("collection_fee.dva", None, {"kind": "percent_cap", "rate_bp": 100, "cap_kobo": 30_000, "vat_bp": 0}),
    (
        # Paystack transfer fees: ₦10 up to ₦5,000; ₦25 from ₦5,001 to ₦50,000; ₦50 above ₦50,000.
        "transfer_fee",
        None,
        {
            "kind": "bands",
            "unit": "kobo",
            "bands": [
                {"min": 0, "max": 500_001, "amount_kobo": 1_000},
                {"min": 500_001, "max": 5_000_001, "amount_kobo": 2_500},
                {"min": 5_000_001, "max": None, "amount_kobo": 5_000},
            ],
        },
    ),
    ("stamp_duty", None, {"kind": "threshold", "threshold_kobo": 1_000_000, "amount_kobo": 5_000}),
    (
        "shopping_fee",
        None,
        {
            "kind": "bands",
            "unit": "items",
            "bands": [
                {"min": 1, "max": 6, "amount_kobo": 100_000},
                {"min": 6, "max": 13, "amount_kobo": 150_000},
                {"min": 13, "max": None, "amount_kobo": 200_000},
            ],
        },
    ),
    (
        # Walker < bicycle < motorbike at every distance (founder, 2026-12-04); see the bands above.
        "delivery_fee.bicycle",
        "uyo",
        {"kind": "bands", "unit": "metres", "bands": BICYCLE_DELIVERY_BANDS},
    ),
    (
        "delivery_fee.motorbike",
        "uyo",
        {"kind": "bands", "unit": "metres", "bands": MOTORBIKE_DELIVERY_BANDS},
    ),
    (
        # Walker shops on foot, then delivers on foot or by keke/bus, or hands off to a registered
        # rider. Priced with a second earner's payout share (the worst case).
        "delivery_fee.walker",
        "uyo",
        {"kind": "bands", "unit": "metres", "bands": WALKER_DELIVERY_BANDS},
    ),
    # No place named (4B §3.17): one fee per vehicle for all of Uyo, today's 2–4 km band. The
    # bands above price from a place the customer names. Split the zone to price long trips.
    ("delivery_fee.motorbike.flat", "uyo", {"kind": "flat", "amount_kobo": 200_000}),
    ("delivery_fee.bicycle.flat", "uyo", {"kind": "flat", "amount_kobo": 150_000}),
    ("delivery_fee.walker.flat", "uyo", {"kind": "flat", "amount_kobo": 100_000}),
]


def _square(lon: float, lat: float, half: float) -> str:
    pts = [(lon - half, lat - half), (lon + half, lat - half), (lon + half, lat + half), (lon - half, lat + half)]
    pts.append(pts[0])
    return "POLYGON((" + ", ".join(f"{x:.6f} {y:.6f}" for x, y in pts) + "))"


PLACEHOLDER_NOTE = "TODO: placeholder geofence, replace with the surveyed boundary"

# Approximate centres; each geofence is a ~300 m square placeholder.
MARKETS: list[dict[str, Any]] = [
    {
        "slug": "itam",
        "name": "Itam market",
        "community": "Itam",
        "lat": 5.0450,
        "lng": 7.9010,
        "wkt": _square(7.9010, 5.0450, 0.0015),
    },
    {
        "slug": "akpan-andem",
        "name": "Akpan Andem market",
        "community": "Akpan Andem",
        "proper_name": "Akpan Andem",
        "lat": 5.0285,
        "lng": 7.9225,
        "wkt": _square(7.9225, 5.0285, 0.0015),
    },
]

ZONES: list[dict[str, Any]] = [
    {
        "slug": "uyo",
        "name": "Uyo",
        "wkt": "MULTIPOLYGON(((7.85 4.97, 8.00 4.97, 8.00 5.10, 7.85 5.10, 7.85 4.97)))",
    },
]


# ---- Sample price index (Phase 2) ----
# SAMPLE data until the founder supplies the real CSV (`make import-prices`). Prices are
# illustrative naira per unit at Itam and Akpan Andem; quotes built from them log [SAMPLE].
SAMPLE_IMPORT_BATCH = "sample-v2"  # v2: Uyo units (cup, custard bucket, heap, bundle), several per item
SAMPLE_CITY = "uyo"

# Units in Uyo's words (founder, 2026-12-04). Never converted into one another: a customer who
# writes cups is priced by the cup, one who writes custard by the custard bucket. The custard
# bucket is what other cities call a paint bucket (about 4 litres). Leaves are sold in bundles
# of about ₦500. A heap is a small portion (crayfish heaps come in a small waterproof bag).
CUSTARD = ["custard", "custard rubber", "paint bucket", "paint rubber", "paint"]
HALF_CUSTARD = ["half custard", "half paint", "half paint bucket"]
CUP = ["milk cup"]
HEAP = ["portion", "small portion", "small heap"]
BUNDLE = ["bunch"]

# (unit, unit_aliases, est_weight_g, price_itam_naira, price_akpan_andem_naira); the first is the usual unit
SampleUnit = tuple[str, list[str], int, int, int]
# (slug, name, aliases, category, units)
SAMPLE_ITEMS: list[tuple[str, str, list[str], str, list[SampleUnit]]] = [
    (
        "ugwu",
        "Ugwu",
        ["ugu", "fluted pumpkin", "pumpkin leaf", "ikong ubong"],
        "vegetables",
        [("bundle", BUNDLE, 300, 500, 500)],
    ),
    ("waterleaf", "Waterleaf", ["water leaf", "mmong mmong ikong"], "vegetables", [("bundle", BUNDLE, 400, 500, 500)]),
    ("afang", "Afang leaf", ["afang", "okazi", "ukazi"], "vegetables", [("wrap", [], 200, 500, 500)]),
    ("editan", "Editan leaf", ["editan"], "vegetables", [("bundle", BUNDLE, 300, 500, 500)]),
    (
        "bitter-leaf",
        "Bitter leaf",
        ["bitterleaf", "onugbu", "etidot"],
        "vegetables",
        [("bundle", BUNDLE, 200, 500, 500)],
    ),
    ("scent-leaf", "Scent leaf", ["scentleaf", "nchanwu", "efirin"], "vegetables", [("bundle", BUNDLE, 100, 500, 500)]),
    ("uziza", "Uziza leaf", ["uziza"], "vegetables", [("bundle", BUNDLE, 100, 500, 500)]),
    ("okra", "Okra", ["okro", "ladies finger", "etighi"], "vegetables", [("heap", HEAP, 500, 500, 500)]),
    ("garden-egg", "Garden egg", ["garden eggs", "anyara"], "vegetables", [("heap", HEAP, 500, 500, 500)]),
    ("tomatoes", "Tomatoes", ["tomato", "tomatos", "fresh tomatoes"], "vegetables", [("heap", HEAP, 1000, 500, 500)]),
    (
        "tatashe",
        "Tatashe",
        ["tatashi", "red bell pepper", "bell pepper"],
        "vegetables",
        [("heap", HEAP, 500, 500, 500)],
    ),
    (
        "pepper",
        "Pepper",
        ["fresh pepper", "atarodo", "ata rodo", "rodo", "scotch bonnet", "ntokon"],
        "vegetables",
        [("heap", HEAP, 300, 300, 300)],
    ),
    ("onions", "Onions", ["onion", "alubosa"], "vegetables", [("heap", HEAP, 1000, 500, 500)]),
    (
        "garri-white",
        "Garri, white",
        ["garri", "gari", "white garri", "white gari"],
        "staples",
        [("custard bucket", CUSTARD, 2800, 3100, 3000), ("cup", CUP, 220, 300, 300)],
    ),
    (
        "garri-yellow",
        "Garri, yellow",
        ["yellow garri", "yellow gari"],
        "staples",
        [("custard bucket", CUSTARD, 2800, 3300, 3200), ("cup", CUP, 220, 300, 300)],
    ),
    (
        "rice-local",
        "Rice, local",
        ["local rice", "abakaliki rice", "ofada rice"],
        "staples",
        [("cup", CUP, 200, 450, 450)],
    ),
    (
        "rice-foreign",
        "Rice, foreign",
        ["rice", "foreign rice", "parboiled rice"],
        "staples",
        [("cup", CUP, 200, 600, 600)],
    ),
    (
        "beans-brown",
        "Beans, brown",
        ["beans", "brown beans", "honey beans", "oloyin"],
        "staples",
        [("cup", CUP, 200, 550, 550)],
    ),
    ("beans-white", "Beans, white", ["white beans", "black eye beans"], "staples", [("cup", CUP, 200, 450, 450)]),
    (
        "egusi",
        "Egusi",
        ["melon", "melon seed", "egusi seed"],
        "staples",
        [("cup", CUP, 150, 800, 800), ("heap", HEAP, 50, 300, 300)],
    ),
    (
        "ogbono",
        "Ogbono",
        ["apon", "ogbono seed"],
        "staples",
        [("cup", CUP, 150, 1200, 1150), ("heap", HEAP, 50, 400, 400)],
    ),
    (
        "groundnut",
        "Groundnut",
        ["groundnuts", "peanut", "peanuts"],
        "staples",
        [("cup", CUP, 150, 500, 500), ("heap", HEAP, 50, 200, 200)],
    ),
    ("yam", "Yam", ["yam tuber", "abakaliki yam", "udia"], "tubers", [("tuber", ["tubers"], 2500, 2500, 2400)]),
    ("cocoyam", "Cocoyam", ["ede", "ikpong"], "tubers", [("heap", HEAP, 1500, 800, 800)]),
    ("plantain", "Plantain", ["plantains", "ukom"], "tubers", [("bunch", [], 5000, 3500, 3400)]),
    (
        "crayfish",
        "Crayfish",
        ["cray fish", "crayfish whole"],
        "fish",
        [
            ("custard bucket", CUSTARD, 1000, 15000, 14500),
            ("half custard bucket", HALF_CUSTARD, 500, 7800, 7500),
            ("heap", [*HEAP, "small bag", "nylon"], 50, 500, 500),
        ],
    ),
    (
        "crayfish-ground",
        "Crayfish, ground",
        ["ground crayfish", "blended crayfish"],
        "fish",
        [("cup", CUP, 100, 700, 700)],
    ),
    (
        "dry-fish",
        "Dry fish",
        ["dried fish", "smoked fish", "dryfish"],
        "fish",
        [("piece", ["pieces"], 200, 1500, 1500)],
    ),
    ("periwinkle", "Periwinkle", ["isam", "shelled periwinkle"], "fish", [("cup", CUP, 200, 1000, 1000)]),
    ("titus", "Titus fish", ["titus", "mackerel", "frozen fish"], "fish", [("kg", ["kilo"], 1000, 4000, 3900)]),
    ("beef", "Beef", ["meat", "cow meat"], "protein", [("kg", ["kilo"], 1000, 7000, 7000)]),
    ("goat-meat", "Goat meat", ["goat"], "protein", [("kg", ["kilo"], 1000, 9000, 9000)]),
    ("chicken", "Chicken", ["fowl", "frozen chicken"], "protein", [("kg", ["kilo"], 1000, 4500, 4500)]),
    ("kpomo", "Kpomo", ["ponmo", "cow skin"], "protein", [("piece", ["pieces"], 150, 300, 300)]),
    ("snail", "Snail", ["snails", "congo meat"], "protein", [("piece", ["pieces"], 150, 1000, 1000)]),
    ("eggs", "Eggs", ["egg"], "protein", [("crate", ["crates"], 1800, 5500, 5400)]),
    ("palm-oil", "Palm oil", ["red oil", "palm-oil"], "oils", [("litre", ["liter", "l", "ltr"], 950, 1900, 1850)]),
    (
        "groundnut-oil",
        "Groundnut oil",
        ["g/nut oil", "gnut oil", "vegetable oil"],
        "oils",
        [("litre", ["liter", "l", "ltr"], 950, 3000, 2950)],
    ),
    (
        "seasoning-cubes",
        "Seasoning cubes",
        ["maggi", "seasoning", "cubes"],
        "provisions",
        [("pack", ["packs"], 100, 600, 600)],
    ),
    ("salt", "Salt", ["iodized salt"], "provisions", [("pack", ["packs"], 500, 300, 300)]),
    ("ugba", "Ugba", ["oil bean", "ukana"], "provisions", [("wrap", [], 150, 300, 300)]),
    ("fufu", "Fufu", ["akpu", "cassava fufu"], "staples", [("ball", ["balls"], 500, 300, 300)]),
]


# Phase 3: owners for tranches, wallets and payouts until Phase 4 onboards real agents.
SAMPLE_AGENTS: list[tuple[str, str, str]] = [
    ("[SAMPLE] Agent T0", "T0", "bicycle"),
    ("[SAMPLE] Agent T1", "T1", "motorbike"),
]
