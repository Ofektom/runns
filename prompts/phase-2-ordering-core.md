# Phase 2 prompt · Ordering core (customer web + WhatsApp)

Received 2026-12-01. Replaces every earlier Phase 2 prompt and addendum. Verbatim copy below the line.

---

PHASE 2 · ORDERING CORE (customer web + WhatsApp). This replaces every
earlier Phase 2 prompt and addendum. If you started a Phase 2 spec, rewrite
it as docs/specs/phase-2-ordering-core.md.

Read first: CLAUDE.md, docs/PHASES.md, docs/system-design.md §2 (pricing)
and §4 (conversation design), docs/handoff/phase-1-handoff.md §8, and
docs/wireframes/ (README, BRAND.md including "WhatsApp button", and png/
and html/ for customer-start, customer-list, customer-choose,
customer-review, customer-order).

Write the spec from docs/specs/_TEMPLATE.md and STOP for my approval before
writing code. Branch: feat/phase-2-ordering-core → dev.

WHY: customers get a no-signup web channel alongside WhatsApp, so we can
launch on either. On the web, customers deal with their agent inside Runns
(messages, live GPS tracking); WhatsApp is only reached through the
WhatsApp icon. New kinds of runs (courier, errands) must later be addable
without changing core code.

DONE WHEN:
(a) On the web, a customer with no account goes start → list → choose →
    review → phone code, and their order reaches awaiting_payment with a
    correct quote.
(b) On the Meta test number, a customer sends a typed or voiced list and a
    location pin and gets ONE correct, consolidated quote message inside
    the 6-message budget; tapping an option reaches awaiting_payment.
Payment is Phase 3: PaymentProvider stub, "Payment is not live yet".

────────────────────────────────────────
1. PHASE 1 CARRY-OVERS (handoff §8)
- Remove the WEB_ORIGIN alias.
- Cloudinary credentials are required in production.
- Add the `media` table (StoredMedia fields only).
- Add raw-webhook pruning (30 days) to daily_maintenance.
- Geofences load from GeoJSON with `make import-geo FILE=...`. Keep the
  placeholders until I supply real ones.

2. RUN TYPES (open for extension, closed for modification)
- A RunType interface plus a registry. Each run type supplies:
  - key and name;
  - an intake schema (pydantic, versioned) and a web form spec;
  - a WhatsApp intake handler;
  - quote(intake) -> quote lines;
  - legs (shop, deliver);
  - required agent capabilities and allowed vehicle classes (rule-based);
  - a release plan (milestones; built in Phase 3);
  - copy.
- Core (orders, state machine, channels, ledger later) never imports a
  concrete run type. Enforce this with an import-boundary test.
- orders.run_type, plus orders.details JSONB validated by that type's
  schema and version. Line items stay generic (order_items). A run type adds
  its own tables only through its own migration.
- A contract test suite that every registered run type must pass.
- Build ONLY "market" (Itam, Akpan Andem). Add a minimal "courier" type in
  tests only, to prove a second type plugs in with no edits to core.
  Run types are enabled per setting; only market is enabled. The web start
  screen shows the others as "Coming soon".

3. SHARED ORDERING CORE
- One OrderService drives both channels through ChannelAdapter (web,
  whatsapp). Same parser, quote, state machine, SupplyCheck and copy.
- Customers are keyed by phone (E.164). The same person is one customer on
  both channels.
- Orders: orders, order_items, order_events, with the full status enum from
  system-design §5. Implement only quote → awaiting_payment, cancel and
  expire, all through orders.state_machine.transition() with a row lock and
  an event row (CLAUDE.md 6).
- SupplyCheck interface: the Phase 2 stub returns available. Phase 4 builds
  the real one.
- Keep the conversation engine channel-agnostic, so a future "webchat"
  adapter needs no core changes. Do NOT build a web chatbot.

4. CUSTOMER WEB CHANNEL (Next.js, no signup). Build to match the
   customer-* wireframes (png for layout, html for exact copy, spacing and
   colours).
- Routes, mobile-first: /order (start) → list → choose → review →
  /o/{token} (order page).
- Start:
  - run type;
  - delivery map pin with "Use my current location", plus a landmark
    field. Outside every zone, a polite decline plus a waitlist lead;
  - market: Itam / Akpan Andem / Nearest;
  - slot (section 9).
- List:
  - an item picker with price-index autocomplete (English, Pidgin, Ibibio
    aliases);
  - each item is "Spend up to ₦" (Type A) or "Quantity" (Type B, index
    price plus buffer);
  - "Paste a list" goes through the same ParserProvider and comes back as
    editable rows;
  - an optional voice note (same SpeechProvider, English, at most 2 min);
  - an unpriced item asks for a max spend;
  - the ₦5,000 minimum basket is shown and enforced.
- Choose:
  - vehicle class: Bicycle, Walker + motorbike (walker shops, a rider
    delivers), Motorbike. Options come from the run type's rules
    (distance, weight); forbidden ones are hidden; each shows its total
    fee;
  - agent: "Best match (recommended)" by default, or a list of available
    agents showing first name, initials or photo, rating, completed runs
    and distance;
  - NEVER show agent phone numbers or contact details;
  - Phase 2 uses an AgentDirectory interface with a stub returning seeded
    sample agents marked [SAMPLE]. A pick that declines or times out
    (90 s, Phase 4) falls back to best match.
- Review:
  - cost breakdown, plus the "held safe" note;
  - name and phone, then a one-time SMS code at checkout (no account, no
    password) through OtpProvider. Rate-limit sends per phone and per IP,
    with a resend countdown;
  - consent to the privacy notice (timestamp and policy version);
  - "Pay ₦X" → stub.
- Order access: an unguessable /o/{token} link, also stored in an
  HttpOnly cookie on that device. "Find my order" sends a fresh link after
  an SMS code.
- Order page in Phase 2: status, items, quote and progress, polling every
  10 s (CLAUDE.md 20). Build the Phase 4 parts from the customer-order
  wireframe behind feature flags, OFF: live purchases and approvals,
  "Message your agent", and the live map.
- A simple /privacy page with placeholder copy marked
  [FOUNDER TO REVIEW]. Its footer says "Runns is a product of
  [COMPANY LEGAL NAME]", which Meta needs to approve the display name.
- Accessibility: real labels, 44 px targets, keyboard navigable, visible
  focus. Copy is plain English, naira formatted as ₦1,234, and never says
  "escrow" (the existing scan must cover the web copy).

5. WHATSAPP BUTTON (component <WhatsAppButton />, rules in BRAND.md)
- The ONLY WhatsApp element on the customer web screens: an icon button,
  top right on every screen, with NO visible text label. Accessible name
  aria-label="WhatsApp", nothing more specific.
- Link from ONE config value:
  NEXT_PUBLIC_WHATSAPP_CHAT_URL=https://wa.me/2349079095259?text=Hi%20Runns
  - A test checks it is a one-to-one wa.me link, never a group.
  - Hidden if unset. Never hard-code the number anywhere else.
- Use the OFFICIAL WhatsApp logo file from Meta's brand resources,
  unmodified: no recolouring, effects or added elements. Keep Meta's clear
  space around the logo. Replace the hand-drawn icon in the wireframes.
- Config NEXT_PUBLIC_WHATSAPP_MODE = "human" | "assistant" (default
  "human").
  - "human": the official logo only.
  - "assistant": a glowing ring AROUND the button, outside the logo's clear
    space and never overlapping or touching the logo:
    - Runns colours (#075E54 to #25D366), a soft outer glow;
    - a slow pulse of about 2 s, CSS only;
    - under prefers-reduced-motion, a static ring.
  Build both now; switching modes needs no code change.
- Tests: the logo element is byte-identical in both modes, the ring exists
  only in "assistant" mode, and reduced motion removes the animation.
- The number +2349079095259 is staffed by humans on the WhatsApp Business
  app until the Cloud API bot is live. It then moves to the Cloud API, and
  the link never changes.

6. WHATSAPP CHANNEL (channels/whatsapp behind ChannelAdapter; domain code
   never imports it). Built and tested on the Meta test number.
- GET /v1/webhooks/whatsapp verification (WA_VERIFY_TOKEN).
- POST:
  - verify X-Hub-Signature-256 (HMAC-SHA256, WA_APP_SECRET) on the raw
    bytes;
  - persist the raw payload and defer a job in the same transaction;
  - return 200 in under 200 ms;
  - a bad signature gets 401 and no work.
- Dedupe inbound by message.id (unique constraint) before acting.
- Status callbacks (sent, delivered, read, failed) store Meta's pricing
  block (billable, category) on wa_messages, so message cost is measured,
  not guessed.
- Outbound through an outbox:
  - write the wa_messages row with an idempotency key before sending;
  - a retry never double-sends (check the stored wamid first);
  - Graph API version from settings;
  - enforce Meta's limits: body ≤ 1024 chars, ≤ 3 reply buttons with titles
    ≤ 20 chars, list rows ≤ 10. Tests fail on any breach.
- Track the 24-hour service window and the 72-hour free entry window.
  Store ctwa_clid, ref code and source from Click-to-WhatsApp referrals.
- A per-phone rate limit in Postgres (no Redis).
- Conversation engine (conversations table: state plus context JSON):
  - messages 1 and 2 of system-design §4's customer flow, and message 3 as
    the payment stub;
  - "cancel", "help" and "agent" work in every state. "agent" flags the
    conversation for human handover (admin list endpoint plus audit_log; no
    UI yet);
  - off-topic guard (CLAUDE.md 12);
  - message 1 links the privacy notice and records consent;
  - a location pin resolves to a zone; a typed landmark without a pin gets
    one consolidated request for a pin;
  - market choice is a list message.
- Count business messages per order. Tests assert: at most 2 to reach the
  quote and at most 3 to reach awaiting_payment, happy path included.
- If a quote body would pass 1024 chars, show the first lines plus "and N
  more" and link the web quote page /q/{token} (read-only, unguessable,
  expires with the quote).
- Env: WA_APP_SECRET, WA_VERIFY_TOKEN, WA_ACCESS_TOKEN, WA_PHONE_NUMBER_ID,
  WA_BUSINESS_ACCOUNT_ID, WA_GRAPH_VERSION. Mask phones to the last 4 digits
  in logs.
- `make wa-simulate` posts signed fake webhooks locally, for testing without
  a phone.
- deploy/whatsapp/README.md:
  - sandbox setup (test number, System User permanent token, webhook URL
    from Settings.public_base_url, subscribe to "messages");
  - the later MIGRATION of +2349079095259 from the WhatsApp Business app to
    the Cloud API: export chats, delete the Business app account, register
    on the Cloud API, set the webhook, smoke test, then set
    NEXT_PUBLIC_WHATSAPP_MODE=assistant.

7. LIST PARSING (ParserProvider)
- Rules first:
  - normalise the text;
  - fuzzy-match price-index names and aliases;
  - extract quantities and units ("2 paint rubber garri", "ugwu 1000");
  - classify Type A (naira cap) or Type B (quantity and unit).
- Call the LLM only for lines the rules can't resolve:
  - structured output validated by a pydantic schema;
  - send the list text only, no phone numbers or names;
  - provider Anthropic, PARSER_MODEL from env (default claude-haiku-5-5),
    ANTHROPIC_API_KEY.
- The LLM never sets prices; it only maps text to items, quantities and
  units.
- Unresolved items show as "not priced: <text>" with an edit path (web: a
  max-spend field). Never guess silently.
- Log tokens and cost in kobo per order, to test the ₦30 AI-cost
  assumption.
- A golden test set of at least 40 real-style Uyo lists (Pidgin, typos,
  mixed A and B). `make import-golden FILE=lists.txt` adds real customer
  lists (anonymised) later. Tests use a fake provider.

8. VOICE NOTES (SpeechProvider)
- Ingest via ingest_remote() as MediaKind.voice_note (private, ≤ 10 MB).
  Web uploads go through the same validation.
- English only (CLAUDE.md 16). Non-English, low-confidence or over-2-minute
  audio gets one polite request to type the list.
- In the SPEC, compare at least two speech-to-text providers on: Nigerian
  English accuracy, confidence and language signals, Ogg/Opus and browser
  audio support, cost per minute in naira, and free credits. Recommend one
  for my approval. Build behind the interface with a fake for tests.

9. DELIVERY SLOTS
- Next-day (order by 21:00, setting) is the default.
- Same-day is behind orders.same_day_enabled=false. Phase 3 wires the float
  check (CLAUDE.md 19). When it's off, the web shows "Today · Not available
  right now".

10. OTP AND SMS (OtpProvider, with an SmsSender used later for
    notifications)
- In the SPEC, compare at least two Nigerian SMS providers on: cost per
  SMS, DND/transactional routing, delivery rate and sender ID approval.
  Recommend one.
- Codes: 6 digits, 5-minute expiry, 5 tries, hashed at rest.

11. PRICE INDEX (catalog)
- price_index_items (name, aliases, unit, category) and price_observations
  (market, price_kobo, source, observed_at). The quote uses the median of
  recent observations per market.
- `make import-prices FILE=prices.csv`. Columns: name, aliases (pipe
  separated), unit, price_itam, price_akpan_andem. Idempotent.
- Seed about 40 SAMPLE items until I supply the real CSV. Quotes from
  sample data are marked [SAMPLE] in logs.
- Admin read endpoint for the index; the edit UI is Phase 5.

12. QUOTE AND PRICING (pricing.service_fee per CLAUDE.md 17; every rate from
    fee_rules and settings)
- Quote = shopping (Type A caps + Type B index price plus buffer) +
  shopping fee (item-count bands) + delivery fee (vehicle distance bands,
  market to pin) + the cost-plus service fee.
- Transfer fees are TIERED as seeded (₦10 / ₦25 / ₦50). Stamp duty is ₦50
  per tranche of ₦10,000 or more. Plan tranches on the worst case the
  dispatch rule allows. Round half up to the nearest ₦10.
- Cost lines depend on the channel:
  - WhatsApp: 6 messages × ₦14;
  - web: the SMS code, the expected SMS notification fallbacks per order,
    and chat relays to WhatsApp-mode agents (all Phase 4 costs, priced from
    settings now).
  Phase 3 adds the real collection fee per payment method.
- quote_version on the order. Quotes expire after 30 minutes (setting); an
  expired confirmation returns a refreshed quote, not an order.
- Unit tests compute the system-design §2 samples per channel. Put the
  computed table in the handoff (basket, tranches, variable cost, service
  fee, customer pays, profit) so claude.ai can correct the design doc. The
  typical basket must give ₦360 on WhatsApp under these rules.

13. PHASE 4 SEAMS (design now in the spec, build in Phase 4; do not build
    beyond the flags and interfaces)
- Data model: order_messages (order, sender role, body, media public_id,
  created_at, read_at). CustomerNotifier interface.
- Record in docs/PHASES.md under Phase 4:
  - real AgentDirectory and 90-second acceptance;
  - live tracking on /o/{token} with the same GPS tracking the agent PWA
    uses;
  - LIVE PURCHASE APPROVALS:
    - each purchase posted with a photo and price;
    - within the quote: unlocks automatically after a review window
      (setting, default 5 minutes) unless the customer reports a problem,
      and can be approved straight away;
    - over the cap, a substitute or an extra item needs the customer's
      approval; no answer within 10 minutes (setting) means the item is
      skipped;
    - the delivery PIN confirms the final hand-over;
  - order chat between web customer and agent:
    - polling every 10 s, every message kept as dispute evidence;
    - phone numbers, bank account numbers and payment requests
      automatically masked in both directions;
    - for WhatsApp-mode agents, customer messages are relayed in batches,
      billed to Runns (not the agent) and priced into the web service fee;
  - the rider can call the customer only from pickup to delivery; the
    number is hidden before and after. Masked calling is a later option;
  - web notifications through CustomerNotifier:
    - web push (PWA, VAPID) first, SMS fallback when push isn't confirmed
      within 2 minutes;
    - used for "needs your OK", "out for delivery + delivery PIN" and
      "delivered".
- Also in docs/PHASES.md: Phase 3 = Paystack checkout (web) and dedicated
  account (WhatsApp), money held and released by milestones.
- docs/system-design.md: add a section "Customer web channel and run types"
  with the decisions in this prompt.

14. LIMITS: API process under 400 MB and database under 400 MB
(CLAUDE.md 21). Every job idempotent. No new infrastructure.

SPEC MUST ALSO COVER:
- the RunType interface in code, and exactly which files a future courier
  run adds (no core edits);
- web routes and data flow;
- the conversation state diagram and the message-by-message budget;
- data model changes and the migration plan;
- how a slow LLM or speech call (worker job, never the webhook) keeps the
  customer informed without spending extra messages (at most one
  acknowledgement, counted in the budget);
- failure modes (Meta down, LLM down, SMS down, unparseable list);
- the provider comparisons (speech, SMS);
- the per-channel cost table;
- risks: fake orders, agent poaching off-platform, abandoned checkouts;
- open questions for me.

At the end: a PR into dev, CI green, and docs/handoff/phase-2-handoff.md
with the computed pricing table per channel, measured WhatsApp message
costs, AI cost per order from a sandbox run, and the OTP cost, ending with
the "ready for review" line.
