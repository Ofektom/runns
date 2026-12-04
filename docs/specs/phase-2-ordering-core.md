# Phase 2 spec · Ordering core (customer web + WhatsApp)

Status: **Approved and built** (handoff: `docs/handoff/phase-2-handoff.md`)
Phase prompt: 2026-12-01 (`prompts/phase-2-ordering-core.md`). Replaces every earlier Phase 2 prompt.
Branch: `feat/phase-2-ordering-core` → `dev`
Inputs read: CLAUDE.md, `docs/PHASES.md`, `docs/system-design.md` §2, §4 and §5 (state diagram), `docs/handoff/phase-1-handoff.md` §8, `docs/wireframes/` (README, BRAND.md "WhatsApp button", customer-start, customer-list, customer-choose, customer-review, customer-order from `dev` at `0196618`).

## 1. Goal

Customers can order a market run with no account, on either channel, through one shared ordering core:

- **(a) Web:** start → list → choose → review → SMS code, and the order reaches `awaiting_payment` with a correct quote.
- **(b) WhatsApp (Meta test number):** a typed or voiced list plus a location pin gets ONE consolidated quote message, within the 6-message budget; tapping an option reaches `awaiting_payment`.

Payment is Phase 3. A `PaymentProvider` stub answers "Payment is not live yet".

New kinds of run (courier, errands) plug in later as new files, with no edits to core. A test-only courier type proves it in this phase.

## 2. Scope

**In scope**

1. Phase 1 carry-overs: remove `WEB_ORIGIN`, require Cloudinary in production, `media` table, raw-webhook pruning, `make import-geo`.
2. `RunType` interface, registry, contract tests and import-boundary test. `market` built; `courier` in tests only.
3. Shared core: `OrderService`, customers keyed by E.164 phone, orders, items, legs, events, quotes, the full status enum, and the transitions quote → awaiting_payment, cancel and expire. `SupplyCheck` stub.
4. Channel-agnostic conversation engine; `ChannelAdapter` for `whatsapp` and `web`.
5. Customer web channel: `/order` → list → choose → review → `/o/{token}`, `/q/{token}`, "Find my order", `/privacy`, `<WhatsAppButton />`.
6. WhatsApp channel: webhook, signature check, dedupe, outbox, status and pricing capture, service and free-entry windows, referrals, rate limit, messages 1–3, `make wa-simulate`, `deploy/whatsapp/README.md`.
7. List parsing (rules first, LLM fallback), golden set of at least 40 lists, `make import-golden`.
8. Voice notes (WhatsApp and web) through `SpeechProvider`.
9. Delivery slots: next-day default; same-day behind a setting.
10. `OtpProvider` and `SmsSender` interfaces with one real provider and a fake.
11. Price index tables, `make import-prices`, about 40 [SAMPLE] items, admin read endpoint.
12. Quote and pricing per CLAUDE.md 17, per channel; quote versions and expiry.
13. Phase 4 seams: feature flags, `CustomerNotifier` interface, `order_messages` design; `docs/PHASES.md` and `docs/system-design.md` updates.

**Out of scope** (later phases)

- Taking money, DVAs, checkout, ledger journals and the real collection fee per payment method (Phase 3).
- A real `AgentDirectory`, dispatch, 90-second acceptance, the real `SupplyCheck`, live purchases and approvals, order chat, live map, web push and SMS notifications (Phase 4). Only flags, interfaces and the design are built now.
- A web chatbot (explicitly excluded). Admin UI for the price index and the handover list (Phase 5).
- Same-day float check (Phase 3).

## 3. Design

### 3.1 Module layout (backend)

```
app/
  runtypes/
    base.py            RunType ABC, FormSpec, QuoteOption, LegSpec, Requirements, ReleasePlan, CopyPack
    registry.py        discovers app/runtypes/*/ packages, filters by setting run_types.enabled
    market/            __init__.py (registers), intake.py, rules.py, quote.py, whatsapp.py, copy.py
  orders/              models, state_machine.transition(), service.OrderService, supply.SupplyCheck, tokens
  pricing/             service_fee(), tranche planner, channel cost lines
  catalog/             (exists) + price_index models, autocomplete, import_prices, import_geo, MapsProvider
  conversation/        engine (pure), states, replies (channel-neutral Reply objects), guard
  channels/            base.ChannelAdapter, web/adapter.py, whatsapp/ (webhook, client, renderer, limits, outbox, windows)
  parsing/             ParserProvider (rules + anthropic + fake), SpeechProvider (deepgram + fake), ogg duration
  customers/           customers, consent, leads, otp (OtpProvider, SmsSender: termii + fake), rate_limit
  payments/            PaymentProvider protocol + NotLiveProvider stub
  notify/              CustomerNotifier protocol only (Phase 4 builds it)
```

Boundary rules, enforced by `tests/test_import_boundaries.py` (an AST scan, no new dependency):

- `orders`, `pricing`, `conversation`, `channels`, `payments`, `customers`, `catalog` never import `app.runtypes.<concrete>`. They import only `app.runtypes.base` and `app.runtypes.registry`.
- Nothing outside `app/channels/whatsapp/` imports `app.channels.whatsapp` (except `app/main.py`, which mounts its router, and the job registration).
- Run types never import `app.channels.whatsapp`; their WhatsApp intake handler works on channel-neutral `InboundEvent` and returns `Reply` objects.

### 3.2 Run types

```python
# app/runtypes/base.py (shape; names final at build)
class RunType(ABC):
    key: ClassVar[str]                      # "market"
    name: ClassVar[str]                     # "Market run"
    intake_version: ClassVar[int]           # bumps when Intake changes
    Intake: ClassVar[type[BaseModel]]       # validates orders.details for this version
    copy: ClassVar[CopyPack]                # titles, descriptions, prompts per channel

    def web_form(self) -> FormSpec: ...     # field kinds: location, market_choice, slot, item_list, text, choice, money
    async def whatsapp_intake(self, ctx: IntakeContext, event: InboundEvent) -> IntakeResult: ...
        # consumes text / voice transcript / pin / button events, returns updated intake + Replies
    def requirements(self, intake: BaseModel, m: Measures) -> Requirements: ...
        # allowed vehicle classes (from distance_m, est_weight_g) + agent capabilities
    def quote(self, intake: BaseModel, ctx: PricingContext) -> list[QuoteOption]: ...
        # one option per allowed vehicle class: item lines, shopping fee, delivery fee;
        # the core adds the service fee through pricing.service_fee()
    def legs(self, intake: BaseModel, vehicle: VehicleClass) -> list[LegSpec]: ...
        # market: bicycle/motorbike -> [shop+deliver by one agent]; walker -> [shop (foot), deliver (open: walker on any transport or a registered rider)]
    def release_plan(self, intake: BaseModel, option: QuoteOption) -> ReleasePlan: ...
        # descriptor of milestones (M1, M2...); Phase 3 executes it
    def upgrade_details(self, details: dict, from_version: int) -> dict: ...  # old details -> current schema
```

- `orders.run_type` (string) and `orders.details` (JSONB) + `orders.details_version`. `OrderService` validates `details` with `registry.get(run_type).Intake` before every write.
- Line items stay generic in `order_items`. A run type that needs its own tables adds them in its own Alembic migration under `migrations/versions/` named `*_runtype_<key>_*.py`.
- **Registry:** `registry.discover()` imports every sub-package of `app.runtypes` (via `pkgutil`), each of which calls `register(TypeClass)`. `registry.enabled()` filters by the setting `run_types.enabled` (default `["market"]`). The public config endpoint returns every registered type plus the "coming soon" list from `run_types.coming_soon` (default: Send a package, Other errands) so the start screen can show them disabled.
- **Contract suite** `tests/runtypes/test_contract.py`, parametrised over every registered type (including the test courier): intake schema round-trips; `web_form()` uses only known field kinds; `requirements()` returns at least one vehicle class for a sample intake; `quote()` returns integer-kobo lines and one option per allowed class; `legs()` is non-empty and every leg has a vehicle; `release_plan()` sums to the item budget; copy has no "escrow" and fits Meta limits; `whatsapp_intake()` handles a text event and a cancel.
- **Courier in tests only:** `tests/runtypes/courier/` (`__init__.py`, `intake.py`, `quote.py`, `copy.py`). A fixture registers it and enables it in settings; an end-to-end test quotes a courier order through `OrderService` and the web API. No file under `app/` changes for it.

**Exactly what a future real courier run adds (no core edits):**

| File | What |
| --- | --- |
| `backend/app/runtypes/courier/__init__.py` | `register(CourierRunType)` |
| `backend/app/runtypes/courier/intake.py` | `CourierIntakeV1` (pickup pin + landmark, drop-off pin + landmark, parcel size, recipient name) |
| `backend/app/runtypes/courier/rules.py` | vehicle classes by size and distance |
| `backend/app/runtypes/courier/quote.py` | pickup and delivery fee lines from its own `fee_rules` codes |
| `backend/app/runtypes/courier/whatsapp.py` | intake handler (two pins, size buttons) |
| `backend/app/runtypes/courier/copy.py` | copy per channel |
| `backend/migrations/versions/*_runtype_courier_*.py` | only if it needs its own tables |
| `backend/tests/runtypes/courier/...` | it automatically joins the contract suite |
| Data, not code | add `"courier"` to `run_types.enabled`; insert its `fee_rules` rows (new codes are registered by the type itself through `fee_rules.register_rule_model()`) |

The web needs no change as long as the type's `FormSpec` uses existing field kinds (`location` ×2, `choice`, `text`). A type that needs a brand-new field kind adds one renderer under `web/components/order/fields/`.

### 3.3 Market run rules

- Markets: Itam, Akpan Andem, or "Nearest" (resolved to the closest active market by distance at quote time; the order stores both `market_choice` and the resolved `market_id`).
- **Distance:** `MapsProvider.distance_m(market, pin)`. Phase 2 implementation: straight line (PostGIS geography) × `geo.road_factor` (setting, default 1.3). A routing provider can replace it later behind the same interface.
- **Weight:** each price-index item has `est_weight_g` per unit. Type B: quantity × unit weight. Type A: cap ÷ index price × unit weight. Unpriced: `orders.unpriced_item_weight_g` (default 1,000 g).
- **Vehicle classes** (settings `market.vehicle_rules`):

  | Class | Shown when | Delivery fee rule | Earners paid |
  | --- | --- | --- | --- |
  | Bicycle | distance ≤ 4,000 m and weight ≤ 15,000 g | `delivery_fee.bicycle` | 1 |
  | Walker | always | `delivery_fee.walker` (new code, seeded with the motorbike bands) | 2 (worst case: the walker may hand delivery to a rider) |
  | Motorbike | always | `delivery_fee.motorbike` | 1 |

  Forbidden classes are hidden, not greyed (prompt). The note under the options explains why, as in the wireframe. "Best for this list" badge: the cheapest allowed option.

### 3.4 Shared ordering core

- **Customers** keyed by `phone_e164` (unique). WhatsApp gives a verified phone; the web binds the phone only after the SMS code. The same phone on both channels is one customer.
- **Order statuses** (Postgres enum, full set from system-design §5): `draft`, `quoted`, `awaiting_payment`, `expired`, `funded`, `refunded`, `agent_assigned`, `shopping`, `extra_approval`, `out_for_delivery`, `arrived`, `disputed`, `completed`, `settled`, plus `cancelled` (needed by the prompt; not on the diagram, flagged in §6).
- **`orders.state_machine.transition(order_id, event, actor, **data)`**: `SELECT ... FOR UPDATE`, validates against the transition table, sets `status`, writes `order_events` (from, to, event, actor type and id, data), and writes outbox rows (outbound messages, deferred jobs) in the same transaction. Nothing else sets `orders.status` (a test greps for assignments).
- **Transitions built in Phase 2:**

  | From | Event | To | Who |
  | --- | --- | --- | --- |
  | `draft` | `quote` | `quoted` | system |
  | `quoted` | `requote` (edit, option change, refresh) | `quoted` (quote_version + 1) | customer / system |
  | `quoted` | `confirm` (option chosen, quote fresh, SupplyCheck available, customer known) | `awaiting_payment` | customer |
  | `quoted` | `confirm` on an expired quote | `quoted` (refreshed quote returned, **no** awaiting_payment) | customer |
  | `draft`, `quoted`, `awaiting_payment` | `cancel` | `cancelled` | customer / admin |
  | `quoted` | `expire` (quote TTL passed, timer job) | `expired` | system |
  | `awaiting_payment` | `expire` (unpaid after `orders.payment_window_minutes`, default 30) | `expired` | system |

  Every other edge in the enum is declared in the table as "Phase 3/4" and refused with a clear error, so later phases only add rows.
- **Quotes**: each version is a row in `order_quotes`. `orders.quote_version` and `orders.current_quote_id` point at the latest. Quotes expire after `orders.quote_ttl_minutes` (default 30). Timers are procrastinate jobs scheduled at creation (`schedule_at`), idempotent (they check status and version before acting).
- **SupplyCheck** protocol `check(order) -> SupplyResult(available: bool, reason)`; Phase 2 `StubSupplyCheck` returns available. Called at `confirm`, so Phase 4 only swaps the implementation.
- **AgentDirectory** protocol `available(order, vehicle) -> list[AgentCard]` (first name, initials, photo public_id, rating, completed runs, distance, badge). Phase 2 `SampleAgentDirectory` returns three agents from code, each marked `is_sample=True` and shown with "[SAMPLE]" in logs and a small "Sample" tag in the UI. No phone or contact field exists on `AgentCard`, so it can't leak. The order stores `agent_preference` (`best_match` or `{"ref": "<opaque id>"}`).
- **PaymentProvider** protocol; `NotLiveProvider.start_payment()` returns `not_live`. Web "Pay ₦X" shows "Payment is not live yet. We'll message you when it is." WhatsApp message 3 says the same.
- **OrderService** is the only entry point both channels use: `start_draft`, `set_items`, `quote`, `select_option`, `confirm`, `cancel`, `public_view`. It calls the run type through the registry, `pricing`, `SupplyCheck`, `AgentDirectory`, and sends outbound text only through `ChannelAdapter`.

### 3.5 Pricing (CLAUDE.md 17)

`pricing.service_fee(quote_inputs, channel)`:

```
service fee = collection fee + Σ tranche transfer fees + Σ stamp duty + payout share × earners
            + channel comms cost + AI cost − commission% × (shopping fee + delivery fee) + target margin
rounded half up to the nearest ₦10, never below ₦0
```

- **Collection fee**: `collection_fee` rule (DVA 1%, cap ₦300) on **everything the customer pays, including the service fee itself**, solved by iterating to a fixed point (converges in 2–3 steps). Phase 3 swaps in the fee per payment method.
- **Tranches**: planned on the worst case the dispatch rule allows. Basket ≤ 2 × T0 cap → T0 caps; ≤ 2 × T1 cap → T1 caps; else T2. Full caps, then the remainder. Transfer fee per tranche from the tiered `transfer_fee` bands (₦10 / ₦25 / ₦50); stamp duty ₦50 per tranche ≥ ₦10,000.
- **Channel comms cost** (settings):
  - WhatsApp: `pricing.customer_messages_per_order` (6) × `pricing.message_cost_kobo` (₦14) = ₦84.
  - Web: `pricing.web.otp_sms_per_order` (1) + `pricing.web.sms_fallbacks_per_order` (1) × `pricing.sms_cost_kobo` (₦15), plus `pricing.web.agent_relays_per_order` (2) × ₦14 = **₦58**. The SMS cost default is a conservative placeholder until the Termii rate card is in (§6).
- **AI cost**: `pricing.ai_cost_kobo` (₦30) stays as the priced assumption; real usage is logged in `ai_usage` per order to test it (expected far lower, see §3.10).
- **Type B price**: median of observations for that item and market in the last `pricing.index_window_days` (14), falling back to the other market, then to any age with a log warning. × quantity × (1 + `pricing.type_b_buffer_bp`, default 10%), rounded to the nearest ₦100 (`pricing.type_b_round_kobo`). Reproduces the wireframe: garri ₦3,100 → about ₦3,400; crayfish 2 × ₦1,200 → about ₦2,600.
- **Minimum basket** `orders.min_basket_kobo` (₦5,000) on Type A caps + Type B estimates; unpriced items without a cap don't count and block checkout.
- Quotes built from any `is_sample` price log `[SAMPLE]` and set `order_quotes.is_sample`.
- Each `order_quotes` row stores the cost breakdown (every variable cost line), the fee-rule versions used and the totals, so profit per order can be audited.

**Computed samples** (seeded rules; bicycle at 2.6 km → ₦800; motorbike at 5 km → ₦1,400; these replace the §2 table, see §6):

| Sample | Channel | Tranches priced | Variable cost | Service fee | Customer pays on top of food | Runns profit |
| --- | --- | --- | --- | --- | --- | --- |
| Small: 4 items, ₦8,000, bicycle | WhatsApp | 1 (T0: ₦8,000) | ₦248.80 | ₦180 | ₦1,980 (24.8%) | ₦201.20 |
| | Web | 1 | ₦222.50 | ₦150 | ₦1,950 (24.4%) | ₦197.50 |
| Wireframe: 6 items, ₦13,300, bicycle | WhatsApp | 2 (T0: ₦10,000 + ₦3,300) | ₦367.20 | ₦220 | ₦2,520 (18.9%) | ₦197.80 |
| | Web | 2 | ₦341.00 | ₦200 | ₦2,500 (18.8%) | ₦204.00 |
| **Typical: 8 items, ₦20,000, bicycle** | **WhatsApp** | 2 (T0: 2 × ₦10,000) | ₦500.60 | **₦360** ✓ | ₦2,660 (13.3%) | ₦204.40 |
| | Web | 2 | ₦474.30 | ₦330 | ₦2,630 (13.2%) | ₦200.70 |
| Typical, served by a T1 agent | either | 1 actual | −₦75 | unchanged | unchanged | ≈ ₦279 |
| Large: 15 items, ₦50,000, motorbike | WhatsApp | 2 (T1: 2 × ₦25,000) | ₦574.00 | ₦260 | ₦3,660 (7.3%) | ₦196.00 |
| | Web | 2 | ₦548.00 | ₦240 | ₦3,640 (7.3%) | ₦202.00 |
| Large, walker | WhatsApp | 2 | ₦584.00 | ₦270 | ₦3,670 (7.3%) | ₦196.00 |
| | Web | 2 | ₦558.00 | ₦250 | ₦3,650 (7.3%) | ₦202.00 |

Profit stays within ₦200 ± ₦5 by construction (rounding only). These rows become `tests/pricing/test_samples.py`; the handoff repeats the table from the test output. The wireframe's ₦190 service fee and ₦2,490 bicycle total are sample data; the real web figure for that basket is ₦200 and ₦2,500.

### 3.6 Conversation engine and WhatsApp messages

The engine (`app/conversation/engine.py`) is a pure function:
`step(state, context, InboundEvent) -> (new_state, new_context, [Command], [Reply])`.
`InboundEvent` is channel-neutral (text, transcript, location, choice id, media). `Reply` is channel-neutral (body, up to N choices, link, kind=`buttons|list|text`). The WhatsApp adapter renders `Reply` into Graph payloads and enforces Meta's limits; a future webchat adapter would render the same `Reply` objects. Commands call `OrderService`.

**States**

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> awaiting_list: any message → M1 (welcome, privacy link, market list)
    awaiting_list --> collecting: list text / voice / pin / market choice
    collecting --> collecting: the other half arrives (list or pin)
    collecting --> need_pin: list but no pin after debounce → one pin request
    need_pin --> parsing: pin received
    collecting --> parsing: list + pin present
    parsing --> quoted: parse job done → M2 quote (order: draft → quoted)
    parsing --> awaiting_list: voice rejected / unparseable → one "please type your list"
    quoted --> parsing: "edit"/new list text → re-parse → M2' (requote)
    quoted --> quoted: "stockfish 2000" (max spend for an unpriced item) → M2'
    quoted --> awaiting_payment: option tapped → M3 stub (quoted → awaiting_payment)
    quoted --> quoted: option tapped on expired quote → M2' refreshed
    awaiting_payment --> idle: expire / cancel
    quoted --> idle: expire / cancel
    note right of idle: "cancel", "help", "agent" work in every state.\n"agent" sets handover_requested_at + audit_log row.
```

**Message budget (customer, per order)**

| # | Trigger | Runns sends | Interactive | Category | Count |
| --- | --- | --- | --- | --- | --- |
| 1 | First message ("Hi", ad click with ref code) | Welcome, how it works in 2 lines, privacy notice link ("By continuing you agree…": consent recorded with policy version and time), ask for list + pin, slot line ("Delivered tomorrow by 1 pm, order by 9 pm") | **List message**: Itam / Akpan Andem / Nearest | service | 1 |
| 2 | List (text or voice) + pin, parsed | Type A lines (₦ caps), Type B lines (quantity, about ₦), "not priced: X — reply 'X 2000' to add it", market, distance, food budget, fees per vehicle, slot, held-safe line | **Buttons** when ≤ 2 allowed classes (+ Edit list); otherwise a **list message** (Bicycle ₦X, Walker + motorbike ₦Y, Motorbike ₦Z, Edit list) | service | 1 |
| 3 | Option tapped, SupplyCheck OK | Total, "Payment is not live yet", order link `/o/{token}` | none | service | 1 |
| 4–6 | Phase 3/4 (paid, out for delivery + PIN, confirm delivery) | — | — | — | (budgeted) |

**Happy path: 2 messages to the quote, 3 to `awaiting_payment`.** Non-happy paths spend from the same 6: one pin request (only when a list comes without a pin), one "please type your list" (voice rejected), one slow-parse acknowledgement, a re-quote after an edit. Each is counted per order in `wa_messages.order_id`; the engine refuses a seventh customer business message per order and logs `message_budget_exceeded` instead (except replies to "help"/"agent", which are logged as over-budget but still sent).

Tests (`tests/conversation/test_budget.py`): typed happy path ≤ 2 / ≤ 3; voice happy path ≤ 2 / ≤ 3; list-then-pin with debounce ≤ 2 / ≤ 3; list without pin ≤ 3 / ≤ 4; slow parse with ack ≤ 3 / ≤ 4; every path ≤ 6.

**Slow LLM or speech call, without spending messages:** the webhook never calls a provider. The inbound job runs the engine; parsing or transcription runs in its own job. While it runs:

1. Free signals first: the inbound message is marked **read** and a **typing indicator** is shown (Cloud API `status: read` + `typing_indicator`; neither is a billable message). The job refreshes the indicator every 20 s, up to the slow-parse threshold.
2. Only if the job is still running after `conversation.ack_after_seconds` (default 25), send **one** acknowledgement ("Got your list, working out prices now…"). It is counted in the budget and sent at most once per order.
3. If the parse fails after retries, send one message asking the customer to type the list (or, if the LLM is down, the rules-only result with unresolved lines shown as "not priced").

**Other rules**

- **Pin debounce:** the customer often sends list and pin as separate messages. After a list without a pin, wait `conversation.pin_wait_seconds` (default 45) for a pin before sending the single pin request ("Please send your location pin: tap 📎 → Location"). A typed landmark is stored and included.
- **Zone:** a pin outside every active zone gets a polite decline plus "We'll tell you when we reach you" and a `leads` row (phone, point, source `whatsapp`).
- **Market list** is an interactive list message; no answer means "Nearest".
- **Off-topic guard** (CLAUDE.md 12): a message with no resolvable item, no command word and no pending question gets a short redirect ("I can help with market runs and your Runns orders…"), at most once per 10 minutes per phone, and no LLM call. The LLM parse prompt itself maps only to catalog items.
- **Windows:** `conversations.service_window_expires_at` = last inbound + 24 h; `free_entry_expires_at` = referral first message + 72 h. Outbound outside the service window is refused (no templates in Phase 2) and logged.
- **Referrals:** the `referral` object's `ctwa_clid`, `source_id`, `source_type` and a ref code stripped from the first text ("Hi Runns RX-IG-07") are stored on the customer and conversation.
- **Rate limit:** `rate_limits` table, per phone (`wa.inbound_per_minute`, default 20); above it, messages are stored but not processed and no reply is sent.
- **Long quote:** if the M2 body would exceed 1,024 characters, show the first lines, "and N more", and a link to `/q/{token}` (read-only, unguessable, expires with the quote).
- **Meta limits** enforced in `channels/whatsapp/limits.py`: body ≤ 1,024; ≤ 3 reply buttons, titles ≤ 20; list rows ≤ 10, row title ≤ 24, description ≤ 72, button label ≤ 20; header ≤ 60. The renderer raises on breach; tests render every copy template with worst-case data (40-item list, longest market and item names, ₦999,999 prices) and fail on any breach.

### 3.7 WhatsApp channel

- `GET /v1/webhooks/whatsapp`: `hub.mode=subscribe` + `hub.verify_token == WA_VERIFY_TOKEN` (constant-time) → echo `hub.challenge`; else 403.
- `POST /v1/webhooks/whatsapp`: read raw bytes; verify `X-Hub-Signature-256` as HMAC-SHA256 with `WA_APP_SECRET` (constant-time); bad or missing → **401, nothing stored**. Good → insert `wa_webhook_events` (raw JSONB) and `defer_in_tx(process_wa_event, event_id)` in one transaction → 200. No other work. A test asserts p95 < 200 ms over 50 posts against the local DB.
- `process_wa_event` job: splits the payload into messages and statuses. **Inbound dedupe**: insert into `wa_messages` with `wamid` UNIQUE (`ON CONFLICT DO NOTHING`); a duplicate stops there. Voice: `ingest_remote()` downloads the media as `MediaKind.voice_note` (private, ≤ 10 MB), records a `media` row, then defers `transcribe_voice`.
- **Statuses** (sent, delivered, read, failed): update the outbound `wa_messages` row by `wamid`; store `pricing.billable`, `pricing.category`, `pricing.pricing_model` and `conversation` id/origin from Meta. Message cost is measured from these, not guessed.
- **Outbox**: a `wa_messages` row (direction `out`, status `queued`, `idempotency_key` UNIQUE = `{order or conversation}:{purpose}:{version}`) is written in the same transaction as the state change, with a deferred `send_wa_message` job. The job sends only if the row has no `wamid`; on success it stores the `wamid`. A retry after a crash between the Graph call and the commit is the one gap: the job first checks the row, and the Graph request carries no client idempotency, so the residual risk is one duplicate in that crash window (logged; accepted).
- Graph base URL and version from settings (`WA_GRAPH_VERSION`, setting `wa.graph_version` overrides). Phones masked to the last 4 digits in every log line (a structlog processor masks E.164 patterns globally).
- `billed_to` on `wa_messages`: `customer_order` (priced into the order), `runns` (help/handover/off-topic), `agent` (Phase 4).
- **Human handover**: "agent" sets `conversations.handover_requested_at`, writes `audit_log` (`conversation.handover_requested`), and replies once ("A person from Runns will reply here soon"). `GET /v1/admin/conversations?handover=open` lists them (ops role). While handover is open, the bot stops auto-replying except for "cancel".
- **`make wa-simulate`**: `backend/scripts/wa_simulate.py` posts signed payloads to `localhost:8000` (text, location, list/button reply, voice from a local `.ogg` served by the dev-only fake media client, status callbacks with pricing). `--scenario happy|voice|no-pin|offtopic`.
- **`deploy/whatsapp/README.md`**: sandbox setup (Meta app, test number, System User permanent token with `whatsapp_business_messaging` and `whatsapp_business_management`, webhook URL `{public_base_url}/v1/webhooks/whatsapp`, verify token, subscribe to `messages`) and the later migration of +2349079095259 from the Business app to the Cloud API (export chats, delete the Business app account, register on the Cloud API with 2-step PIN, set the webhook, smoke test with wa-simulate's checklist on a real phone, set `NEXT_PUBLIC_WHATSAPP_MODE=assistant`).

### 3.8 Customer web channel

**Routes** (App Router, mobile-first, `app/(customer)/`):

| Route | Screen | Wireframe |
| --- | --- | --- |
| `/order` | Start: run type (others "Coming soon"), map pin + "Use my current location" + landmark, market, slot | customer-start |
| `/order/list` | Item picker, Spend up to / Quantity rows, Paste a list, Voice note, minimum basket | customer-list |
| `/order/choose` | Vehicle options with total fees, Best match or sample agents | customer-choose |
| `/order/review` | Summary, cost breakdown, held-safe note, name, phone, SMS code, consent, "Pay ₦X" | customer-review |
| `/o/[token]` | Order page: status, items, quote, progress, polling every 10 s; Phase 4 cards behind flags | customer-order |
| `/q/[token]` | Read-only quote (linked from long WhatsApp quotes) | — (uses the review cost card) |
| `/order/find` | "Find my order": phone → SMS code → a fresh link by SMS | — (simple form; gap noted) |
| `/privacy` | Placeholder notice marked [FOUNDER TO REVIEW]; footer "Runns is a product of [COMPANY LEGAL NAME]" | — |

**Data flow**

```
/order (client state) ──POST /v1/locations/resolve──▶ zone, market distances (or decline + POST /v1/leads)
/order/list ──GET /v1/catalog/items?q=&market=──▶ autocomplete
            ──POST /v1/parse/text──▶ rows (rules) + job id if lines need the LLM ──GET /v1/parse/jobs/{id}
            ──POST /v1/parse/voice (Ogg/Opus)──▶ job id ──GET /v1/parse/jobs/{id}
/order/choose ──POST /v1/orders──▶ order (draft→quoted) with one option per vehicle; sets HttpOnly draft cookie
              ──GET /v1/orders/current/agents──▶ sample agents
              ──PATCH /v1/orders/current {vehicle, agent, items}──▶ requote
/order/review ──POST /v1/otp {phone, purpose: checkout}──▶ sent (resend countdown from response)
              ──POST /v1/orders/current/checkout {name, phone, code, consent_version}──▶
                   verify code → bind customer → confirm → awaiting_payment, /o/{token}, order cookie
                   (expired quote → 409 with the refreshed quote; the page shows the new total)
              "Pay ₦X" ──POST /v1/orders/by-token/{token}/pay──▶ {status: "not_live"}
/o/{token} ──GET /v1/orders/by-token/{token} every 10 s;  POST …/cancel
/order/find ──POST /v1/otp {purpose: find_order} ──POST /v1/orders/find──▶ SMS with a fresh link
```

- Form state for start and list lives in `sessionStorage` until the order is created at Choose; after that the server is the source of truth.
- **Tokens**: order access tokens are 32 random bytes (base64url), stored as SHA-256 hashes in `order_access_tokens`. The draft cookie (`runns_draft`) and order cookie (`runns_orders`, up to 5 tokens) are HttpOnly, Secure, SameSite=Lax (links from SMS and WhatsApp must work), first-party through the existing `/api` rewrite. `/order` offers "Continue your order" when the cookie holds one.
- **Map**: MapLibre GL with OpenFreeMap tiles by default (founder, 2026-12-02: free, no key, commercial use allowed; `NEXT_PUBLIC_MAP_STYLE_URL` switches style), a draggable pin, `navigator.geolocation` for "Use my current location". Without a key the map is replaced by the location button and the landmark field, so the flow still works.
- **Voice in the browser**: browsers record WebM (Chrome) or MP4 (Safari), but CLAUDE.md 10 accepts only Ogg/Opus. The page encodes to Ogg/Opus in the browser with `opus-recorder` (WASM encoder, MIT), capped at 2 minutes with a visible timer. The server validates the bytes as Phase 1 does, so nothing else gets through.
- **Phase 4 parts** from the customer-order wireframe (Needs your OK, Bought so far, Your money, Message your agent, live map, delivery PIN card) are built as components behind settings flags `features.order_live_purchases`, `features.order_chat`, `features.order_live_map` (all false), returned by `GET /v1/public/config`. With flags off, the page shows status, items, quote and progress only. They render from fixtures in Storybook-free vitest tests only.
- **WhatsAppButton** (`web/components/brand/whatsapp-button.tsx`): Meta's official WhatsApp logo file, unmodified, committed at `web/public/brand/whatsapp/` with its source and licence note; clear space per Meta's guide; `aria-label="WhatsApp"`, no text; link from `NEXT_PUBLIC_WHATSAPP_CHAT_URL`, hidden if unset; `NEXT_PUBLIC_WHATSAPP_MODE=human|assistant`. The assistant ring is a sibling element outside the logo's clear-space box: conic/radial gradient `#075E54` → `#25D366`, soft glow, 2 s CSS pulse, static under `prefers-reduced-motion`. Tests (vitest + Playwright): the logo element's serialized HTML is identical in both modes; the ring exists only in assistant mode; under reduced motion the ring's `animation-name` is `none`; the URL is a one-to-one `https://wa.me/<digits>` link (rejects `chat.whatsapp.com` and group invites); a grep test finds the phone number nowhere in `web/` or `backend/app/` except `.env.example` files and docs.
- **Accessibility**: real `<label>`s, 44 px targets, keyboard navigable, visible focus, `aria-live` for the running total and the resend countdown, naira as `₦1,234` via one `formatNaira()`. Playwright runs axe on each customer screen (no serious violations).
- **Copy scan**: `check-copy.mjs` already covers `app`, `components`, `public`; it is extended to `lib/copy`. The backend gets `tests/test_copy_escrow.py`, scanning every run-type `CopyPack`, conversation template and SMS template.

### 3.9 Price index

- `price_index_items`: `slug`, `name`, `aliases text[]` (English, Pidgin, Ibibio), `unit`, `unit_aliases text[]` (paint, paint rubber, mudu, cup, bunch, litre, tuber…), `category`, `est_weight_g`, `is_sample`, `is_active`.
- `price_observations`: `item_id`, `market_id`, `price_kobo`, `source` (`import`, `sample`, `agent_receipt`, `admin`), `observed_at`, `import_batch` (SHA-256 of the file), UNIQUE (`item_id`, `market_id`, `source`, `import_batch`).
- `make import-prices FILE=prices.csv` (columns `name, aliases, unit, price_itam, price_akpan_andem`): upserts items by normalised name and adds observations; importing the same file twice changes nothing. A dry-run flag prints what would change.
- Seed: about 40 [SAMPLE] items with Itam and Akpan Andem prices (ugwu, waterleaf, afang, editan, garri white/yellow, crayfish, ground crayfish, stockfish, dry fish, periwinkle, palm oil, groundnut oil, tomatoes, pepper, onions, rice, beans, yam, plantain, egusi, ogbono, etc.), marked `is_sample`.
- Autocomplete and fuzzy matching run in memory: the active index (≈ 100 items) is cached per process and refreshed when an import changes the max `updated_at` (checked at most once a minute). Matching uses `rapidfuzz` (small C extension, new dependency).
- `GET /v1/admin/price-index` (ops, finance): items with aliases and the current median per market, freshness and sample flag.

### 3.10 List parsing and voice

**ParserProvider** = `RulesParser` then, for unresolved lines only, `LlmParser`.

- Rules: lowercase, strip emojis and bullets, split lines and commas, normalise naira forms ("1k", "₦1,000", "1000naira", "N1000"), extract quantity + unit ("2 paint rubber garri", "garri 2 paint"), a bare naira amount means Type A ("ugwu 1000"), fuzzy-match names and aliases (score ≥ `parser.match_threshold`, default 85).
- LLM (`AnthropicParser`): `PARSER_MODEL` (default `claude-haiku-5-5`), `ANTHROPIC_API_KEY`, official `anthropic` SDK, structured output (`messages.parse` with a pydantic schema), effort `low`, 20 s timeout, 2 retries. The request contains only the unresolved lines (digits that look like phone numbers masked) and the candidate catalog list (id, name, aliases, unit). Output: `[{line, item_id | null, quantity_milli | null, unit | null, cap_kobo | null}]`; any `item_id` not in the candidate list is discarded. **The LLM never returns prices.**
- Anything still unresolved becomes a row "not priced: <text>" needing a max spend (web field; WhatsApp "reply 'X 2000'").
- **Cost logging**: `ai_usage` (order or conversation, provider, model, purpose `parse|speech`, input and output tokens, audio seconds, cost in kobo from settings `ai.price_*` and `fx.ngn_per_usd`). Expected: Haiku 5.5 is $0.10/$0.50 per MTok, so a 1,500-in / 500-out parse costs about $0.0004 ≈ ₦0.60; a 1-minute voice note at Deepgram's $0.0048/min ≈ ₦7. The handoff reports the measured figure against the ₦30 assumption.
- **Golden set**: `tests/parsing/golden/lists.yaml`, ≥ 40 real-style Uyo lists (Pidgin, typos, mixed A/B, bullet and comma lists, local names) with expected items. Tests run rules + a fake LLM that answers from a fixture. Pass bar: 100% of expected rows matched or flagged "not priced" (never mismatched silently). `make import-golden FILE=lists.txt` appends anonymised lists (phone numbers and names stripped) with `expected: TODO`; such entries are skipped until filled in.

**SpeechProvider**

- WhatsApp voice notes arrive as Ogg/Opus; web uploads are Ogg/Opus (encoded in the browser). Both go through the Phase 1 validation and `MediaKind.voice_note` (private).
- Duration is read from the Ogg stream's last granule position before transcription; over `speech.max_seconds` (120) → the one polite request to type the list, no provider call.
- English only: rejected when the detected language isn't English, or language confidence < `speech.min_language_confidence` (0.7), or transcript confidence < `speech.min_confidence` (0.6). The transcript then goes through the same parser.

**Speech-to-text comparison** (prices from vendor pages and third-party trackers on 2026-12-01; ₦ at ₦1,450/$, a little weaker than the official ₦1,358 to leave room for card FX)

| | **Deepgram Nova-3** (recommended) | Google Cloud STT v2 (Chirp) | OpenAI gpt-4o-mini-transcribe |
| --- | --- | --- | --- |
| Nigerian English accuracy | No published en-NG figure; strong on accented English; keyterm prompting can boost local item names (ugwu, editan) | Has an `en-NG` locale, the only one of the three with an explicit Nigerian English model | No published figure; good general WER |
| Confidence and language signals | Per-word and transcript confidence; `detect_language` returns language + confidence | Per-result confidence; language fixed by locale (no detection), so non-English shows up only as low confidence | Language guess only; no confidence score without log-probs |
| Ogg/Opus and browser audio | Ogg/Opus, WebM, MP4 accepted directly | Ogg/Opus accepted (`OGG_OPUS`) | Ogg accepted |
| Cost per minute | $0.0048 ≈ **₦7** (pre-recorded) | $0.016 ≈ ₦23 | ≈ $0.003 ≈ ₦4.40 (token-billed, estimate) |
| Free credits | $200 sign-up credit (≈ 40,000 min) | 60 min/month on v1; check v2 | none |
| Notes | REST via `httpx`, no SDK needed | needs a GCP service account | a second AI vendor; a third-party source lists a 2027-02 retirement date for this model family (unverified) |

**Recommendation: Deepgram Nova-3** for the language and confidence signals the English-only rule needs, direct Ogg/Opus support and the free credit that covers the pilot. Google `en-NG` is the fallback if Deepgram's accuracy on Uyo accents is poor. Before launch, measure word accuracy on 20 recorded sample lists (§6 question 4); the interface makes the swap a config change. Spitch (a Nigerian vendor) was checked but its rates and English model aren't published; worth a sales call if both fall short.

### 3.11 OTP and SMS

- `OtpProvider.send(phone, code, purpose)` and `SmsSender.send(phone, text, category)` (the latter is used by "Find my order" now and by Phase 4 notifications). `TermiiSms` implementation and `FakeSms` (tests and dev; it logs codes only in dev).
- Codes: 6 digits from `secrets`, stored as HMAC-SHA256 with a server key (`OTP_HMAC_KEY`), expiry 5 minutes, 5 tries, then a new code is needed. One active challenge per phone and purpose.
- Rate limits (`rate_limits` table): per phone 3 sends per 15 minutes and 10 per day; per IP 10 per hour; resend allowed after 60 s (`otp.resend_seconds`), which the page shows as the countdown.
- Phones validated as Nigerian mobile numbers and stored as E.164; logs show the last 4 digits only.

**SMS provider comparison** (public figures are thin; confirm rate cards before launch)

| | **Termii** (recommended) | BulkSMS Nigeria | Africa's Talking | Twilio (reference) |
| --- | --- | --- | --- | --- |
| Cost per SMS | ≈ $0.0107 (≈ ₦15) in third-party listings; rate card from sales | ₦5.62–₦6.99 to DND numbers on MTN (published) | not published for Nigeria | $0.27–$0.54 (≈ ₦400+) |
| DND / transactional | Dedicated DND route for transactional and OTP traffic | DND route advertised | not confirmed | international route, often filtered |
| Delivery rate | Nigerian aggregator with direct operator routes, voice and WhatsApp OTP fallbacks | local reseller; no public delivery figures | pan-African, mixed reviews for Nigeria | poor on DND numbers |
| Sender ID approval | Registration through the dashboard; operators approve in days | registration required | registration required | generic IDs blocked by most operators |
| Fit | OTP-specific API (token generation optional; we keep our own hashed codes) and a voice fallback | cheapest per SMS, simpler API | — | too expensive |

**Recommendation: Termii**, for its DND route, OTP focus and failover options. BulkSMS Nigeria is the cheaper alternative if Termii's rate card is much higher than ₦10. The ₦15 placeholder in `pricing.sms_cost_kobo` is replaced by the real rate when the account is open; the handoff reports the measured OTP cost.

### 3.12 Delivery slots

- Settings `orders.slots`: `[{key: "morning", label: "Tomorrow morning", deliver_by: "13:00"}, {key: "afternoon", deliver_by: "17:00"}, {key: "evening", deliver_by: "20:00"}]` (all enabled; the wireframe shows the first). `orders.next_day_cutoff` = "21:00" Africa/Lagos: after it, "tomorrow" becomes the day after.
- `orders.same_day_enabled` = false: the web shows "Today · Not available right now" (disabled), WhatsApp never offers it. Phase 3 wires the float check.

### 3.13 Phase 4 seams (designed now, built in Phase 4)

- **Walker delivery is open (founder, 2026-12-02).** The option is called just "Walker"; Bicycle and Motorbike stay separate options. The walker shops on foot and then delivers by any means: themselves on any transport (keke, bus, taxi, own bike) with Trip mode on, or by handing off to a **registered** Runns rider. No unregistered couriers. The walker stays answerable for the order, Trip mode GPS is required on whoever carries the goods, and the customer's delivery PIN closes the order. Phase 2 stores the delivery leg with vehicle `open`; Phase 4 records the actual mode at hand-off. Pricing keeps two earners (the worst case). Update (founder, 2026-12-04): Walker is the cheapest option. Its delivery bands sit below bicycle's, and bicycle's sit below motorbike's, at every distance (Phase 2.3, migration 0010). Guest couriers (QR or code hand-off to someone not on Runns) were considered and left out; they could come later behind a setting.

- `order_messages` (Phase 4 migration, **not** created now): `id`, `order_id`, `sender_role` (`customer|agent|rider|runns`), `sender_id`, `body` (masked), `media_public_id`, `relayed_via` (`web|whatsapp`), `relay_batch_id`, `created_at`, `read_at`. Kept as dispute evidence (no pruning while an order can be disputed).
- `CustomerNotifier` protocol in `app/notify/base.py`: `notify(order, kind: needs_ok|out_for_delivery|delivered, data)`. No implementation in Phase 2.
- The three feature flags in §3.8.
- `docs/PHASES.md`: Phase 3 line becomes "Paystack checkout (web) and dedicated account (WhatsApp), money held and released by milestones"; Phase 4 gets the list from the prompt (real AgentDirectory and 90-second acceptance; live tracking on `/o/{token}`; live purchase approvals with the 5- and 10-minute settings and the delivery PIN; order chat with masking and batched relays billed to Runns; rider calls only from pickup to delivery; CustomerNotifier with web push first and SMS fallback after 2 minutes).
- `docs/system-design.md`: new section "Customer web channel and run types" with this prompt's decisions. CLAUDE.md says that file is claude.ai's, so the section is written out in the handoff (§5) for claude.ai to add to the Claude Docs master and then to this repo; this PR doesn't edit the file.

### Data model changes

All money `BIGINT` kobo, ids UUIDv7, timestamps UTC.

| Table | Key columns and constraints |
| --- | --- |
| `media` | `kind`, `public_id` UNIQUE, `resource_type`, `delivery_type`, `format`, `bytes`, `sha256`, `version`, `width`, `height`, `duration`, `created_at` (StoredMedia fields only) |
| `customers` | `phone_e164` UNIQUE, `name`, `wa_name`, `first_channel`, `acquisition_source`, `ref_code`, `ctwa_clid`, `consent_version`, `consent_at`, `last_address` (point + landmark + zone, JSONB), timestamps |
| `leads` | `phone_e164` (nullable), `point geography`, `landmark`, `source` (`web|whatsapp`), `consent_at`, `created_at` |
| `conversations` | `customer_id`, `channel`, `state`, `context JSONB`, `order_id`, `service_window_expires_at`, `free_entry_expires_at`, `referral JSONB`, `handover_requested_at`, `handover_resolved_at`, `last_inbound_at`, timestamps |
| `wa_webhook_events` | `raw JSONB`, `received_at`, `processed_at` (pruned after 30 days) |
| `wa_messages` | `direction`, `wamid` UNIQUE (nullable for queued out), `idempotency_key` UNIQUE (out), `conversation_id`, `customer_id`, `order_id`, `type`, `body JSONB`, `status`, `billable`, `pricing_category`, `pricing_model`, `billed_to`, `counts_toward_budget`, `error`, timestamps |
| `rate_limits` | PK (`bucket`, `window_start`), `count` (pruned after 2 days) |
| `otp_challenges` | `phone_e164`, `purpose`, `code_hmac`, `expires_at`, `attempts`, `consumed_at`, `ip`, `created_at` (pruned after 1 day) |
| `price_index_items`, `price_observations` | §3.9 |
| `orders` | `code` (`RN-` + sequence from 1001), `run_type`, `details JSONB`, `details_version`, `status` enum, `channel`, `customer_id` (nullable until checkout), `market_choice`, `market_id`, `zone_id`, `delivery_point geography`, `landmark`, `distance_m`, `slot_key`, `slot_date`, `vehicle_class`, `agent_preference JSONB`, `basket_kobo`, `total_kobo`, `quote_version`, `current_quote_id`, `payment_expires_at`, `is_sample`, timestamps |
| `order_items` | `order_id`, `position`, `price_index_item_id` (nullable), `raw_text`, `name`, `kind` (`A|B|unpriced`), `cap_kobo`, `quantity_milli`, `unit`, `unit_price_kobo`, `buffer_kobo`, `est_kobo`, `est_weight_g` |
| `order_legs` | `order_id`, `seq`, `kind` (`shop|deliver|shop_deliver`), `vehicle_class`, `status` (`planned`); agent columns in Phase 4 |
| `order_events` | `order_id`, `from_status`, `to_status`, `event`, `actor_type`, `actor_id`, `data JSONB`, `created_at` |
| `order_quotes` | `order_id`, `version` (UNIQUE with order), `channel`, `options JSONB`, `selected_option`, `costs JSONB`, `fee_rule_versions JSONB`, `is_sample`, `token_hash` UNIQUE, `expires_at`, `created_at` |
| `order_access_tokens` | `order_id`, `token_hash` UNIQUE, `kind` (`draft|order`), `created_at`, `revoked_at` |
| `ai_usage` | `order_id`, `conversation_id`, `provider`, `model`, `purpose`, `input_tokens`, `output_tokens`, `audio_seconds`, `cost_kobo`, `created_at` |

Indexes on every foreign key, `orders(status, payment_expires_at)`, `wa_messages(order_id)`, GiST on geography columns.

**Migration plan** (each with a downgrade; migrations up/down/up in CI as in Phase 1):

1. `0002_media_and_carryovers`: `media`.
2. `0003_catalog_price_index`: price index tables.
3. `0004_customers_and_whatsapp`: customers, leads, conversations, wa tables, rate_limits, otp_challenges.
4. `0005_orders_core`: status enum, order code sequence, orders, items, legs, events, quotes, access tokens, ai_usage.

Seed additions (`make seed`, idempotent): new settings (below), `delivery_fee.walker` rule, 40 sample items.
**Database size**: about 20 KB per order across all rows; webhook payloads (≈ 3 KB each) pruned at 30 days; drafts with no customer pruned at 7 days. Well under 400 MB at pilot volume.

### API

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/v1/public/config` | public | enabled and coming-soon run types, markets, slots, same-day flag, min basket, feature flags, privacy version |
| POST | `/v1/locations/resolve` | public | pin → zone or outside, distance to each market |
| POST | `/v1/leads` | public | waitlist lead outside zones |
| GET | `/v1/catalog/items` | public | autocomplete (`q`, `market`), with "about ₦X / unit" |
| POST | `/v1/parse/text` | public (rate-limited per IP) | rules result + job id for LLM lines |
| POST | `/v1/parse/voice` | public (rate-limited) | Ogg/Opus upload → job id |
| GET | `/v1/parse/jobs/{id}` | public (job token) | parse/transcribe result |
| POST | `/v1/orders` | public (rate-limited) | create draft + quote; sets draft cookie |
| PATCH | `/v1/orders/current` | draft cookie | change items, vehicle, agent preference → requote |
| GET | `/v1/orders/current/agents` | draft cookie | AgentDirectory (sample) |
| POST | `/v1/otp` | public (rate-limited phone + IP) | send a code (`checkout`, `find_order`) |
| POST | `/v1/orders/current/checkout` | draft cookie | verify code, bind customer, consent, confirm → awaiting_payment or 409 refreshed quote |
| GET | `/v1/orders/by-token/{token}` | token | order page view |
| POST | `/v1/orders/by-token/{token}/cancel` | token | cancel |
| POST | `/v1/orders/by-token/{token}/pay` | token | PaymentProvider stub → `not_live` |
| POST | `/v1/orders/find` | public + code | SMS a fresh order link |
| GET | `/v1/quotes/{token}` | token | read-only quote |
| GET, POST | `/v1/webhooks/whatsapp` | Meta | verify, receive |
| GET | `/v1/admin/price-index` | ops, finance | price index read |
| GET | `/v1/admin/conversations` | ops, support | handover list (`?handover=open`) |

Errors are RFC 9457 problem+json; lists use cursor pagination. OpenAPI regenerated and web types rebuilt (`make types`).

### Money and ledger impact

None. No journals in Phase 2; quotes only. The cost breakdown on each quote is what Phase 3's unit-economics test reads.

### Screens

customer-start, customer-list, customer-choose, customer-review, customer-order (png for layout, html for copy, spacing and colours). Gaps (simplest safe behaviour, listed in the handoff): no wireframe for "Find my order", `/q/{token}`, the outside-zone decline, the voice recording state, or `/privacy`; built with the same components and tone.

### Configuration

**New settings** (defaults): `run_types.enabled` ["market"], `run_types.coming_soon`, `market.vehicle_rules` (bicycle ≤ 4,000 m and ≤ 15,000 g), `geo.road_factor` 1.3, `orders.quote_ttl_minutes` 30, `orders.payment_window_minutes` 30, `orders.slots`, `orders.next_day_cutoff` "21:00", `orders.same_day_enabled` false, `orders.unpriced_item_weight_g` 1000, `pricing.type_b_buffer_bp` 1000, `pricing.type_b_round_kobo` 10000, `pricing.index_window_days` 14, `pricing.sms_cost_kobo` 1500, `pricing.web.otp_sms_per_order` 1, `pricing.web.sms_fallbacks_per_order` 1, `pricing.web.agent_relays_per_order` 2, `conversation.ack_after_seconds` 25, `conversation.pin_wait_seconds` 45, `wa.graph_version`, `wa.inbound_per_minute` 20, `otp.resend_seconds` 60, `otp.max_per_phone_15m` 3, `otp.max_per_phone_day` 10, `otp.max_per_ip_hour` 10, `speech.max_seconds` 120, `speech.min_confidence` 0.6, `speech.min_language_confidence` 0.7, `parser.match_threshold` 85, `ai.price_*` and `fx.ngn_per_usd` 1450, `privacy.policy_version` "2026-12-draft", `features.order_live_purchases|order_chat|order_live_map` false.

**New env vars**: `WA_APP_SECRET`, `WA_VERIFY_TOKEN`, `WA_ACCESS_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_BUSINESS_ACCOUNT_ID`, `WA_GRAPH_VERSION`; `PARSER_PROVIDER` (anthropic|fake), `PARSER_MODEL` (claude-haiku-5-5), `ANTHROPIC_API_KEY`; `SPEECH_PROVIDER` (deepgram|fake), `DEEPGRAM_API_KEY`; `SMS_PROVIDER` (termii|fake), `TERMII_API_KEY`, `TERMII_SENDER_ID`; `OTP_HMAC_KEY`; web `NEXT_PUBLIC_WHATSAPP_CHAT_URL`, `NEXT_PUBLIC_WHATSAPP_MODE`, `NEXT_PUBLIC_MAP_STYLE_URL`.
Production startup refuses fake providers, missing Cloudinary credentials, missing Termii settings (`TERMII_BASE_URL`, `TERMII_API_KEY`, `TERMII_FROM`) and a missing or short `OTP_HMAC_KEY` (extends `check_production_secrets()`). **Removed**: `WEB_ORIGIN`.

**Optional until switched on (founder, 2026-12-02).** The web works before Meta approves the business and before any AI account exists:
- `PARSER_PROVIDER=off` (default): lists are parsed by the rules alone; unmatched lines show as "not priced" with a spend cap. `anthropic` needs `ANTHROPIC_API_KEY`.
- `SPEECH_PROVIDER=off` (default): voice notes are not accepted (the one "please type your list" reply; the web hides the voice button). `deepgram` needs `DEEPGRAM_API_KEY`.
- WhatsApp is off until the `WA_*` secrets are set: the webhook answers 503 and nothing is sent. Setting them turns the channel on; startup then checks they are all present.
**New dependencies**: backend `anthropic`, `rapidfuzz`, `phonenumbers`; web `maplibre-gl`, `opus-recorder`, `@axe-core/playwright` (dev). Memory: the API stays well under 400 MB (the SDKs are imported lazily inside the jobs that use them; measured in the handoff).

### Failure modes

| Failure | Behaviour |
| --- | --- |
| **Meta down / Graph errors** | Webhooks simply stop arriving; nothing to do. Outbound `send_wa_message` retries with backoff (5 tries over ~30 min), then marks the row `failed` and logs `wa_send_failed`; the order state is unaffected (the customer can still open `/o/{token}` from the web). A 131047 "outside window" error is not retried. |
| **LLM down or slow** | Rules-only result. Unresolved lines show as "not priced: …" with the edit path; the quote still goes out. Logged `parser_llm_unavailable`. |
| **Speech provider down** | One message: "We couldn't hear that right now; please type your list." The voice media stays stored for 30 days then is deleted with its row. |
| **SMS provider down** | `/v1/otp` returns 503 problem+json "We couldn't send a code just now"; the page offers retry and the WhatsApp icon. The draft stays. Logged `sms_send_failed`. |
| **Unparseable list** | No item resolved → one message asking to type one item per line with an example; web shows the rows as "not priced" for editing. |
| **Worker restart mid-job** | Every job is idempotent: inbound dedupe by `wamid`; outbound by idempotency key + stored `wamid`; parse jobs keyed by input hash; timers check status and version. |
| **Expired quote at confirm** | Refreshed quote returned (web 409, WhatsApp M2'), never an order. |

## 4. Acceptance criteria

- [ ] Carry-overs: `WEB_ORIGIN` removed (tests updated); production refuses missing Cloudinary credentials; `media` table; `daily_maintenance` prunes `wa_webhook_events` older than 30 days; `make import-geo FILE=…` upserts zones and markets from GeoJSON, placeholders kept.
- [ ] `RunType` interface and registry; `market` built; test `courier` passes the contract suite and quotes end-to-end with no change under `app/`; import-boundary test green; only `market` enabled; others show "Coming soon".
- [ ] Status enum complete; quote → awaiting_payment, cancel and expire go only through `transition()` with row lock and event row; a test fails on any other `status` assignment.
- [ ] Web (done-when a): a Playwright run with fake providers goes start → list → choose → review → SMS code and reaches `awaiting_payment`; the shown total equals `pricing.service_fee` for that basket.
- [ ] WhatsApp (done-when b): `make wa-simulate --scenario happy` and `--scenario voice` reach `awaiting_payment` with ≤ 2 messages to the quote and ≤ 3 total; then the same on the Meta test number from a real phone (screenshots and `wa_messages` rows with Meta pricing in the handoff).
- [ ] Signature: bad or missing signature → 401 and no row; good → 200 in < 200 ms (p95 over 50 local posts); duplicate `message.id` processed once; retried send never double-sends.
- [ ] Meta limits: every template rendered with worst-case data passes; a deliberate breach fails the test.
- [ ] Parser: golden set ≥ 40 lists passes; the LLM receives no phone numbers or names (asserted on the fake's captured input); `ai_usage` rows per order.
- [ ] Voice: English accepted; non-English, low-confidence and > 2 min each give one polite message; web uploads pass the same validation.
- [ ] OTP: 6 digits, hashed, 5 minutes, 5 tries; per-phone and per-IP limits; resend countdown.
- [ ] Pricing: the §3.5 table reproduced by tests per channel; typical basket = ₦360 on WhatsApp; profit within ₦200 ± ₦10 and never below ₦190 on every sample.
- [ ] WhatsAppButton: logo identical in both modes, ring only in assistant mode, reduced motion removes the animation, URL is one-to-one `wa.me`, number appears nowhere else in code.
- [ ] Order page polls every 10 s; Phase 4 cards hidden with flags off; `/privacy` with placeholders; axe clean; `check:copy` and the backend escrow scan green.
- [ ] Lint, mypy --strict, tests, OpenAPI drift, web types, CI green; `docs/PHASES.md`, `docs/system-design.md`, `docs/CHANGELOG.md` updated; handoff written.

## 5. Test plan

- **Unit** (no network; fakes and `respx`): pricing samples and rounding edges; tranche planner; vehicle rules; parser rules and golden set; LLM parser against a fake with recorded structured output; speech gate (language, confidence, duration from real Ogg fixtures); Meta limit checks; engine state transitions and budget counts for every path; OTP hashing, expiry, attempts, limits; phone masking in logs; tokens; copy scans.
- **Integration** (compose Postgres): state machine with concurrent transitions (two confirms on one order → one wins); webhook end-to-end (signed post → job → engine → outbox → fake Graph via `respx`); status callbacks storing pricing; dedupe; timers; import-prices and import-geo idempotency; maintenance pruning; contract suite incl. courier; migrations up/down/up.
- **Web**: vitest for components (WhatsAppButton, cost card, naira formatting, item rows); Playwright on the mock API for the full web flow, the outside-zone decline, expired-quote refresh, axe checks.
- **Manual / sandbox**: Meta test number from a real phone (typed list, voice note, pin, option tap; one non-English voice note); one real Termii OTP; one real Deepgram transcription; record `wa_messages` pricing, `ai_usage` costs and the OTP cost for the handoff; API memory from `process_stats`.

## 6. Risks and open questions

**Risks**

| Risk | Control in Phase 2 |
| --- | --- |
| **Fake orders** (bots creating drafts, SMS pumping on the OTP endpoint) | No order reaches `awaiting_payment` without a verified phone; per-IP limits on quote, parse and OTP endpoints; per-phone OTP limits and Nigerian-mobile-only numbers (blocks international SMS pumping); drafts pruned; nothing is dispatched before payment (Phase 3). Later: Paystack payment is the real filter. |
| **Agent poaching off-platform** | Agents never see customer phones and customers never see agent phones (no contact field exists in `AgentCard`); Phase 4 chat masks phone and bank numbers; the order page states "Your agent never sees your phone number". The rider's call window is Phase 4. Repeat-customer pricing and ratings (Phase 5) give agents a reason to stay. |
| **Abandoned checkouts** | Quote and draft persist with a cookie ("Continue your order"); expired quotes refresh rather than fail; funnel events in `order_events` (quoted, OTP sent, verified, confirmed) let Phase 5 measure drop-off by step; no reminder messages (they would cost money and need templates). |
| **Sample data mistaken for real** | `[SAMPLE]` in logs, `is_sample` on quotes and sample agents, "Sample" tag in the UI. |
| **WhatsApp number migration** | The live number stays on the Business app; all Phase 2 testing uses Meta's test number. The runbook covers the move. |

**Open questions** (each with the default used if unanswered)

1. **`cancelled` status** isn't on the §5 diagram. Default: add it (draft, quoted, awaiting_payment → cancelled) and ask claude.ai to add it to the diagram.
2. **Collection fee base**: on everything the customer pays (incl. the service fee) or excluding it? Default: including (the true cost); the typical basket gives ₦360 either way.
3. **Web comms cost** (₦58: OTP SMS + 1 SMS fallback + 2 relay batches at ₦14). Default as listed; adjust once Phase 4 measures relays.
4. **Speech provider**: approve Deepgram Nova-3? And can you record ~20 sample market lists in your own and others' Uyo accents for an accuracy check before launch? Default: Deepgram; I'll test with synthetic and any recordings you provide.
5. **SMS provider**: approve Termii, open the account, and register a sender ID (suggest `Runns`)? Default: Termii; `FakeSms` until the account exists (the web checkout can't be used on production without it).
6. **Slots**: three next-day slots (by 1 pm, 5 pm, 8 pm) or only "Tomorrow morning" as the wireframe shows? Default: three, all configurable.
7. **Walker + motorbike delivery fee**: same bands as motorbike (as the wireframe's equal ₦2,690 suggests), with a second earner's payout share. Default: yes, as its own rule code so it can diverge.
8. **Map tiles**: resolved: OpenFreeMap (MapTiler's free plan is non-commercial). Originally: OK to create a free MapTiler account (key in Vercel env)? Default: without a key, the map is replaced by the location button + landmark field.
9. **Privacy notice and legal name**: placeholders `[FOUNDER TO REVIEW]` and `[COMPANY LEGAL NAME]` until you supply them; policy version `2026-12-draft`.
10. **Meta test number and tokens**: you create the Meta app, test number and System User token and set the `WA_*` env vars on Render. Default: I build and test with `wa-simulate` until then; done-when (b) on the real test number needs them.
11. **Real prices and geofences**: the CSV and GeoJSON when ready. Default: 40 sample items and the placeholder squares.
12. **Anthropic API key** for the parser on Render. Default: `PARSER_PROVIDER=fake` is refused in production, so the key is needed before the WhatsApp sandbox run.

## 7. Estimate

Large: about 3–4 weeks of focused work, in this order, each step a small conventional commit:

1. Carry-overs, `media` table, import-geo (½ day).
2. Catalog: price index tables, seed, import-prices, autocomplete, admin read (1½ days).
3. Pricing: service fee, tranches, channel costs, sample tests (1 day).
4. Run types: base, registry, market, contract suite, test courier, boundary test (2 days).
5. Orders core: models, state machine, OrderService, quotes, timers, tokens, stubs (2½ days).
6. Parsing: rules, golden set, Anthropic parser, ai_usage; speech gate + Deepgram (3 days).
7. Customers, OTP, Termii, rate limits (1½ days).
8. WhatsApp: webhook, outbox, renderer, limits, windows, engine, budget tests, wa-simulate, deploy README (4 days).
9. Web: config, five screens, WhatsAppButton, order page, find, quote, privacy, voice encoding, map, e2e and axe (5 days).
10. Docs (PHASES, system design section, CHANGELOG), sandbox runs and measurements, handoff, PR (1½ days).
