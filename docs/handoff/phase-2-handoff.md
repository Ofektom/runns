# Phase 2 handoff · Ordering core (customer web + WhatsApp)

For: claude.ai (via the founder)
Status: **Partially complete**: everything is built and tested; the two live checks that need the founder's accounts (the Meta test number from a real phone, one real Termii code and one real Deepgram transcription) are still to do (§4).
PR: https://github.com/Ofektom/runns/pull/21 into `dev` · CI: see the PR checks
Spec: docs/specs/phase-2-ordering-core.md

## 1. What was built

**Ordering core (backend)**
- Run types: `app/runtypes/base.py` (contract), `registry.py` (discovers packages, filters by `run_types.enabled`), `market/` (intake, vehicle rules, quote, legs, release plan, WhatsApp intake, copy). A courier run lives only in `tests/runtypes/courier/` and goes through the same core with no change under `app/`.
- Orders: `app/orders/state_machine.py` (row lock, edge table, `order_events`, deferred jobs, listeners; Phase 3/4 edges declared and refused), `service.py` (`OrderService`: create, update, select, confirm, cancel, expire timers, start_payment, public_view), `slots.py`, `tokens.py`, stubs `supply.py` (SupplyCheck), `agents.py` (three [SAMPLE] agents, no contact fields), `app/payments/base.py` (`NotLiveProvider`), `app/notify/base.py` (CustomerNotifier protocol).
- Pricing: `app/pricing/service_fee.py` (cost-plus per channel, worst-case tranches), `quote.py` (adds the service fee per option, keeps every cost line), `items.py` (Type B estimate).
- Catalog: price index (42 [SAMPLE] items, `make import-prices`), `maps.py` (straight line × 1.3, nearest market, zone lookup), autocomplete and estimate endpoints.
- Parsing: `app/parsing/rules.py` (rules first), `llm.py` (Claude fallback for unresolved lines only), `speech.py` (English-only voice gate, Deepgram), `service.py` (AI cost logging), golden set of 43 lists (`make import-golden`).
- Customers: one customer per phone (`customers/service.py`), Nigerian mobiles only (`phones.py`), SMS codes (`otp.py`), Termii (`sms.py`), Postgres rate limits (`rate_limit.py`); every log line masks phone numbers.

**WhatsApp**
- `app/channels/whatsapp/`: webhook (signature first, store + defer, 503 while off), processor (statuses with Meta pricing, dedupe by `wamid`, 24 h / 72 h windows, referrals and ref codes, per-phone rate limit), outbox (idempotency keys, never double-sends), renderer + Meta limits, Graph client, simulator payloads.
- `app/conversation/`: channel-neutral engine (`engine.py`, pure), templates, runner (commands, jobs), admin handover endpoints.
- `make wa-simulate` (fake Graph on localhost) and `deploy/whatsapp/README.md` (local run, Meta test number, moving +2349079095259, smoke-test checklist).

**Customer web**
- Public API: `/v1/public/config`, `/v1/locations/resolve`, `/v1/leads`, `/v1/parse/*`, `/v1/catalog/estimate`, `/v1/orders` (draft cookie), `/v1/otp`, `/v1/orders/current/checkout`, `/v1/orders/by-token/*`, `/v1/orders/find`, `/v1/quotes/{token}`.
- **Home page `/`** (founder, 2026-12-02: the customer interface is the front door; agents and riders use `/agent`, admins `/admin`): adapted from the landing wireframe for web ordering. Hero with an order box (type a list in your own words; "Get my prices" carries it into the order), a live map of Itam and Akpan Andem with "Get the nearest agent", how it works, "You set the price", earn with Runns (to `/agent`), questions (delivery times from live settings) and the amber closing band.
- Screens (`web/app/(customer)/`): `/order`, `/order/list`, `/order/choose`, `/order/review`, `/o/[token]`, `/q/[token]`, `/order/find`, `/privacy`; `WhatsAppButton`; Phase 4 order-page cards behind flags.

**Migrations:** 0002–0005 (tables) and 0006 (`order_quotes.summary`), each with a downgrade; up/down/up checked in tests.

## 2. Acceptance criteria

| Criterion (from the spec) | Result | Evidence |
| --- | --- | --- |
| Carry-overs: `WEB_ORIGIN` removed; Cloudinary required in production; `media` table; raw webhooks pruned at 30 days; `make import-geo` | Done | commit e590037; `tests/test_health_and_errors.py`, maintenance tests |
| RunType + registry; market built; test courier passes the contract suite and quotes end to end with no change under `app/`; import boundaries; only market enabled; others "Coming soon" | Done | `tests/runtypes/test_contract.py`, `test_market.py`, `tests/test_orders.py::test_courier_orders_through_the_same_core`, `tests/test_import_boundaries.py`, `/v1/public/config` test |
| Status enum complete; quote → awaiting_payment, cancel, expire only through `transition()` with row lock and event row; a test fails on any other `status` assignment | Done | `tests/test_orders.py` (incl. two concurrent confirms: one wins; AST guard) |
| Web (a): start → list → choose → review → SMS code reaches `awaiting_payment`; shown total = `pricing.service_fee` | Done | Playwright `web/e2e/customer.spec.ts` (mocked API, axe); real API + DB: `tests/test_web_api.py::test_web_order_flow_to_awaiting_payment` |
| WhatsApp (b): `wa-simulate` happy and voice reach `awaiting_payment` with ≤ 2 messages to the quote and ≤ 3 total; then the Meta test number from a real phone | **Simulator done; real phone pending** | Local run against a running API: happy 3 messages, voice 3, off-topic 2, outside zone 2; `tests/channels/test_whatsapp.py`, `tests/conversation/test_budget.py`. Real phone needs the Meta app (§4) |
| Signature: bad/missing → 401 and no row; good → 200 in < 200 ms (p95 over 50); duplicate `message.id` processed once; retried send never double-sends | Done | `tests/channels/test_whatsapp.py` |
| Meta limits: every template with worst-case data passes; a deliberate breach fails | Done | `tests/channels/test_render.py` (36 cases) |
| Parser: golden set ≥ 40 passes; LLM gets no phone numbers or names; `ai_usage` rows per order | Done | `tests/parsing/test_golden.py` (43 lists), `test_parsing.py` |
| Voice: English accepted; non-English, low confidence, > 2 min each give one polite message; web uploads pass the same validation | Done | `tests/parsing/test_speech.py`, `tests/test_web_api.py::test_parse_voice`, `tests/channels/test_whatsapp.py::test_voice_note_end_to_end` |
| OTP: 6 digits, hashed, 5 min, 5 tries; per-phone and per-IP limits; resend countdown | Done | `tests/test_customers.py`; countdown on `/order/review` (Playwright) |
| Pricing: §3.5 table per channel; typical basket ₦360 on WhatsApp; profit ₦200 ± ₦10, never below ₦190 | Done | `tests/test_pricing.py`; table below |
| WhatsAppButton: same logo both modes, ring only in assistant mode, reduced motion still, one-to-one `wa.me`, number nowhere else in code | Done (logo file pending, §4) | `web/tests/whatsapp-button.test.tsx` |
| Order page polls every 10 s; Phase 4 cards hidden with flags off; `/privacy` placeholders; axe clean; copy scans | Done | `web/components/order/order-screen.tsx`, `web/tests/order.test.tsx`, Playwright axe checks, `check:copy`, `tests/test_copy_escrow.py` |
| Lint, mypy --strict, tests, OpenAPI drift, web types; PHASES, system-design, CHANGELOG; handoff | Done except system-design (§3) | backend 455 tests; web 46 unit + 17 e2e; `make types` committed |

**Pricing, from the code** (seeded rules; bicycle at 2.6 km, motorbike and walker at 5 km):

| Sample | Channel | Tranches | Variable cost | Service fee | On top of food | Runns profit |
| --- | --- | --- | --- | --- | --- | --- |
| Small: 4 items, ₦8,000, bicycle | WhatsApp | 1 (T0) | ₦248.80 | ₦180 | ₦1,980 (24.8%) | ₦201.20 |
|  | Web | 1 (T0) | ₦222.50 | ₦150 | ₦1,950 (24.4%) | ₦197.50 |
| Wireframe: 6 items, ₦13,300, bicycle | WhatsApp | 2 (T0) | ₦367.20 | ₦220 | ₦2,520 (18.9%) | ₦197.80 |
|  | Web | 2 (T0) | ₦341 | ₦200 | ₦2,500 (18.8%) | ₦204 |
| Typical: 8 items, ₦20,000, bicycle | WhatsApp | 2 (T0) | ₦500.60 | **₦360** | ₦2,660 (13.3%) | ₦204.40 |
|  | Web | 2 (T0) | ₦474.30 | ₦330 | ₦2,630 (13.2%) | ₦200.70 |
| Large: 15 items, ₦50,000, motorbike | WhatsApp | 2 (T1) | ₦574 | ₦260 | ₦3,660 (7.3%) | ₦196 |
|  | Web | 2 (T1) | ₦548 | ₦240 | ₦3,640 (7.3%) | ₦202 |
| Large, walker | WhatsApp | 2 (T1) | ₦584 | ₦270 | ₦3,670 (7.3%) | ₦196 |
|  | Web | 2 (T1) | ₦558 | ₦250 | ₦3,650 (7.3%) | ₦202 |

**Measured locally:** API peak memory at start 115 MB (budget 400 MB; the Anthropic SDK is imported only inside parse jobs). Rules-only parse cost ₦0; a 1,500-in / 500-out Claude Haiku 5.5 call prices at ₦0.58 and a minute of Deepgram at ₦6.96 with the seeded rates, against the ₦30 AI cost priced into each order. Real Meta message prices, the Termii OTP price and real AI usage are still to be recorded from the sandbox run.

## 3. Deviations

- **Walker replaces "Walker + motorbike"** (founder, 2026-12-02): the walker shops on foot, then delivers by any transport with Trip mode on or hands off to a registered rider; no unregistered couriers. Delivery leg stored with vehicle `open`; priced for two earners. Fee code `delivery_fee.walker`.
- **AI parsing and voice notes are optional, off by default** (founder): `PARSER_PROVIDER=off` parses by rules only; `SPEECH_PROVIDER=off` refuses voice notes politely. Production needs a key only for a provider that is switched on. **WhatsApp is off until all five `WA_*` secrets are set** (webhook answers 503); production refuses a half-set configuration.
- **Termii settings come only from the environment** (founder): `TERMII_FROM` (or `TERMII_SENDER_ID`), `TERMII_BASE_URL` (per account), `TERMII_CHANNEL` (default `dnd`); no sender ID in code.
- **`docs/system-design.md` was not edited.** CLAUDE.md reserves it for claude.ai, so the section the prompt asked for is in §5 below for claude.ai to add.
- **Message budget keeps reserves.** Side messages (pin request, voice rejection, "working on it", prompts) are sent only while 3 messages remain; quotes while 1 remains; welcome, confirmation and cancellation may use the last. On a bad-luck path the confirmation still fits within 6. The market-choice confirmation was dropped (it spent a message).
- **Shapes:** `RunType.quote()` returns a `Quote` (lines, measures, options, blockers, market) rather than a bare option list; `requirements()` takes settings; `RunType` gained `delivery_place()` and `slot_key()`. Cost breakdowns live per option in `order_quotes.options` plus a `summary` column (migration 0006) instead of a `costs` column.
- **Choosing a vehicle or agent doesn't create a new quote version** (prices don't change). Edits and refreshes do.
- **Web voice notes are transcribed in the upload request** (a note is ≤ 2 minutes; Deepgram answers in seconds); the response has the same shape as the job flow. Pasted text still uses a polled job when the LLM is on.
- **Added endpoints not in the spec:** `POST /v1/catalog/estimate` (the list screen's running total uses the server's estimate rather than repeating the pricing rule in the browser) and `POST /v1/admin/conversations/{id}/resolve-handover` (without it the bot would stay silent forever after "agent").
- **Map tiles: OpenFreeMap instead of MapTiler** (founder): MapTiler's free plan is for non-commercial use and its paid plan is $30/month. OpenFreeMap is free with no key and allows commercial use; the style is configurable (`NEXT_PUBLIC_MAP_STYLE_URL`). If the phone can't draw maps or the tiles fail, the map hides and the location button and landmark still work. Phones move the map with two fingers so the page still scrolls.
- **Home page replaces the Phase 1 placeholder now** (founder), not in Phase 5, and orders on the web rather than only linking to WhatsApp. It has no direct "contact an agent" button: agents' and customers' phone numbers stay private (anti-poaching), and the nearest agent is matched, or picked, at checkout; real agent positions arrive in Phase 4. Fee amounts aren't printed on the page (business numbers live in settings); it says every fee is shown before you pay. Amber text on the green uses `#F7CE70` (5.1:1); the wireframe's `#F2B33D` measures 4.1:1 there, so it is kept for button fills only.
- **MapLibre's worker is served from `/vendor/maplibre/`** (`setWorkerUrl`): the bundler gives MapLibre no usable script URL, so without it no map loads in production. A unit test fails if the served copy differs from the installed package.
- **Typing indicator** is sent once per inbound message, not refreshed every 20 s while parsing.
- **WhatsApp quotes name the delivery date** ("Delivery Thursday 3 December, by 1 pm.") instead of "tomorrow", so a quote made after the 9 pm cutoff is never wrong.
- **Changes after a WhatsApp quote** are merged: a line about an item already on the list replaces it ("stockfish head 2000" sets its spend); other lines are added. There is no "remove item" command; "cancel" and a new list start over.
- **Development only:** media may be fetched over plain http from `localhost` when `APP_ENV=dev` (the simulator's fake Graph).

## 4. Decisions needed

| # | Question | Default in place |
| --- | --- | --- |
| 1 | **Meta logo:** accept Meta's brand terms, download the logo pack and place the green glyph SVG at `web/public/brand/whatsapp/whatsapp-logo.svg` (README there). I didn't accept the terms on your behalf. | Button hidden until the file and `NEXT_PUBLIC_WHATSAPP_CHAT_URL` are set |
| 2 | **Meta test number:** create the app, test number and System User token; set the five `WA_*` on Render; run the smoke checklist in `deploy/whatsapp/README.md` from a real phone. Needed for done-when (b). | WhatsApp off |
| 3 | **Termii:** set `TERMII_BASE_URL`, `TERMII_API_KEY`, `TERMII_FROM` and a generated `OTP_HMAC_KEY` (`openssl rand -base64 48`) on Render; send one real code and note its price. | Production won't start without them |
| 4 | **Claude and Deepgram:** switch on when wanted (`PARSER_PROVIDER=anthropic` + key; `SPEECH_PROVIDER=deepgram` + key); record ~20 sample lists in Uyo accents for an accuracy check. | Both off |
| 5 | **Expired orders:** an order expired by its quote timer stays expired and the customer starts again (the diagram has no edge out of Expired). Allow a requote from `expired` instead? | Start again |
| 6 | **`cancelled`** isn't on the §5 state diagram (draft, quoted, awaiting payment → cancelled). | Added; please add to the diagram |
| 7 | **Collection fee on the service fee too**, and the web comms cost of ₦58 (OTP + SMS fallback + 2 relays). | As in the spec |
| 8 | **Privacy notice wording, company legal name, contact email** (placeholders on `/privacy` and in the footer). | Placeholders, version `2026-12-draft` |
| 9 | **Real prices and geofences** (CSV and GeoJSON). | 42 [SAMPLE] items, placeholder squares |
| 10 | **Ref code format:** codes are read from the first message as `R` + 1–3 letters/digits + 1–3 dash groups (e.g. `RX-IG-07`). Confirm the format growth will use. | That pattern |
| 11 | **Map tiles:** resolved (founder): OpenFreeMap by default (free, no key, no limits, commercial use allowed). It has no uptime guarantee; self-hosting Uyo's tiles on R2 is the fallback, worth doing before Phase 4's tracking page relies on the map. | OpenFreeMap; the map hides itself if tiles fail |

## 5. Suggested design changes

**System design: please add this section** (after "Templates to submit to Meta before launch", or wherever fits):

> ### Customer web channel and run types
>
> - **Two channels, one ordering core.** Customers order on the web (`/order` → list → choose → review → SMS code → `/o/{token}`) or on WhatsApp. Both call the same order service, quote and state machine; only the conversation layer differs. No accounts on either: the web binds a phone only after an SMS code; the same phone on both channels is one customer.
> - **Run types.** A kind of run (market now; courier and errands later) is a package implementing one contract: intake schema, web form fields, vehicle rules, fee lines, legs, release plan and WhatsApp intake. The core never imports a run type; adding one needs no core edits.
> - **Vehicle options for a market run:** Bicycle (within 4 km and 15 kg), **Walker** and Motorbike. The walker shops on foot, then delivers by any transport with Trip mode on, or hands off to a **registered** rider; no unregistered couriers. The walker stays answerable and the delivery PIN closes the order. Walker is priced for two earners.
> - **Pricing per channel.** The service fee includes the channel's message cost: WhatsApp 6 customer messages; web one SMS code, one SMS fallback and two batched agent relays. Each quote stores every cost line.
> - **Message budget with reserves:** at most 6 business messages per WhatsApp order; side messages leave room for the quote and the confirmation.
> - **List parsing:** rules first (local names, naira forms, spoken amounts); only unresolved lines go to an LLM, with phone numbers and names masked and no prices sent; anything still unknown is "not priced" and the customer sets a spend. The LLM and voice notes are optional.
> - **Order states:** `cancelled` added (draft, quoted, awaiting payment → cancelled). An expired quote at confirm returns a fresh quote, never an order.

- **System design §5 diagram:** add `cancelled`; decide on an edge out of `expired` (§4 #5).
- **Phase plan:** Phase 2 is renamed "Ordering core (customer web + WhatsApp)" with both done-when parts; Phase 3 and 4 lines updated per the prompt (done in `docs/PHASES.md`).

**Wireframes**
- **landing:** now the customer home page and an ordering page: an order box replaces the WhatsApp chat mock in the hero; a markets map section ("Too busy for the market?") is added; fees are described, not priced; "Order on WhatsApp" becomes the WhatsApp icon button. Please redraw so the wireframe matches.
- **customer-choose:** "Walker + motorbike" → **"Walker"**, description "Agent shops on foot, then brings it by rider, keke or taxi".
- **customer-start:** "Today · Not available right now" is drawn as a choice; it is built as a non-choosable line (accessibility: a disabled, faded radio fails contrast and has no label).
- **customer-review:** the caption under "Pay ₦X" reads "Card, bank transfer or USSD, when payments go live." until Phase 3.
- **No wireframe yet** (built with the same components and tone): Find my order, `/q/{token}` read-only quote, the outside-zone decline with "Tell me when you reach me", the voice recording state (Stop · 0:12), `/privacy`, the order page before payment (status, list, cost, progress, cancel confirmation).
- The WhatsApp icon in the wireframes is a stand-in; the build uses Meta's file only.

## 6. Known issues and tech debt

- After many edits, the budget can hold back a late requote to protect the confirmation; a tap then confirms at the newest prices (the confirmation states the total; nothing is charged in Phase 2).
- Outbox: a crash after Meta accepts a message but before the commit can send it twice (Graph has no client idempotency key); accepted and logged.
- Typing indicator not refreshed during slow parses.
- The web e2e tests run against a mocked API; the real API is covered by `tests/test_web_api.py`. There is no full-stack browser test.
- Prices are [SAMPLE]; the sample agents and the supply check are stubs; payment is not live.
- Running two backend test sessions at once breaks both (each drops and recreates `runns_test`); run one at a time.
- `make wa-simulate ARGS="--scenario no-pin"` waits for the real 45 s pin timer.

## 7. Config, secrets and setup added

**Backend env (Render)**: `WEB_PUBLIC_URL`; `WA_APP_SECRET`, `WA_VERIFY_TOKEN`, `WA_ACCESS_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_BUSINESS_ACCOUNT_ID`, `WA_GRAPH_VERSION` (all five secrets or none); `PARSER_PROVIDER` (off | anthropic), `PARSER_MODEL`, `ANTHROPIC_API_KEY`; `SPEECH_PROVIDER` (off | deepgram), `DEEPGRAM_API_KEY`; `SMS_PROVIDER` (termii), `TERMII_BASE_URL`, `TERMII_API_KEY`, `TERMII_FROM`, `TERMII_CHANNEL`; `OTP_HMAC_KEY` (generated, ≥ 32 characters). All in `render.yaml` and `backend/.env.example`. **Production won't start without the Termii settings and `OTP_HMAC_KEY`.**

**Web env (Vercel)**: `NEXT_PUBLIC_WHATSAPP_CHAT_URL`, `NEXT_PUBLIC_WHATSAPP_MODE`, `NEXT_PUBLIC_MAP_STYLE_URL` (optional; unset = OpenFreeMap, `off` = no map). See `deploy/vercel/README.md`.

**Settings keys** (seeded, editable in `settings`): `run_types.*`, `market.vehicle_rules`, `geo.road_factor_bp`, `orders.*` (quote TTL, payment window, slots, cutoff, same day, unpriced weight, max items), `pricing.*` (Type B buffer and rounding, index window, SMS cost, web comms counts), `conversation.*` (ack, pin wait, redirect window), `wa.inbound_per_minute`, `otp.*`, `public.max_quotes_per_ip_hour`, `speech.*`, `parser.match_threshold`, `ai.prices`, `fx.ngn_per_usd`, `privacy.policy_version`, `features.*`. Fee rule `delivery_fee.walker`.

**Commands**: `make import-prices FILE=…`, `make import-geo FILE=…`, `make import-golden FILE=…`, `make wa-simulate ARGS="--scenario …"`.

**Manual steps**: run `make seed` after deploying (new settings, the walker fee rule, sample items); the founder steps in §4.

## 8. Ready for the next phase

Phase 3 can rely on:
- Orders in `awaiting_payment` with `total_kobo`, `payment_expires_at` (30 min, expiry job), the chosen option's full cost breakdown in `order_quotes.options` (collection fee, transfer fees, stamp duty, payout share, comms, AI, commission, profit) and the fee-rule versions used.
- `PaymentProvider` (`app/payments/base.py`): swap `NotLiveProvider` for Paystack; `OrderService.start_payment()` and `POST /v1/orders/by-token/{token}/pay` already call it, and the web and WhatsApp confirmations already show its message.
- `state_machine.LATER_EDGES`: move `pay` (awaiting_payment → funded), `refund` and `settle` into `TRANSITIONS`.
- `RunType.release_plan()` gives the tranche plan (amounts and M1/M2 milestones) for each order.
- The ledger and escrow modules don't exist yet; nothing in Phase 2 moves money.

Phase 3 must first: replace the collection fee in `pricing` with the fee per payment method, and add the float check before enabling same-day (`orders.same_day_enabled`).

Phase 2 is ready for review. Share docs/handoff/phase-2-handoff.md with claude.ai for the next prompt.
