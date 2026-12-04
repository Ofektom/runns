# Phase 2.1 spec · Customer app redesign + website

Status: **Approved 2026-12-03 by the founder (review A–I applied) and built** (handoff: `docs/handoff/phase-2.1-handoff.md`)
Phase prompt: 2026-12-02 ("PHASE 2.1 · CUSTOMER APP REDESIGN + WEBSITE"). Spec review: 2026-12-03 (A–I; it supersedes the "MAP PROVIDER DECISION" and "MATCHING, MARKETS AND MAPS" notes).
Branch: `feat/phase-2.1-customer-app` → `dev`
Inputs read:
- CLAUDE.md;
- `docs/specs/phase-2-ordering-core.md`;
- `docs/handoff/phase-2-handoff.md`;
- `docs/wireframes/` from `dev` at `be8ccb5` (PR #24) plus PR #25 (`design/nearest-agents`, merged into this branch; the founder merges #25 on GitHub). Files: README, BRAND.md, the png and html of customer-home, -scan, -items, -location, -agent, -confirm, -tracking and -chat, website-home, -how-it-works, -become-an-agent, -pricing and -help, and landing.

## 1. Goal

The customer side becomes two separate things:

- **A phone app at `/order`.** It looks and feels native and follows the customer wireframes: list → delivery spot → nearest agents → confirm → tracking and chat.
- **A fast, server-rendered website at `/`.** Five pages, one site header and one footer, with every "Open the app" and "Start an order" going to `/order`.

**Customers never see a market.** There are no market names, no market locations and no area picking in the UI, the API or messages.
- The customer sets a delivery spot.
- The system matches the nearest agents automatically.
- The chosen agent's nearest market becomes the order's internal shopping area. It fixes the delivery fee and the ETA, and approvals are checked against it.

Tracking and chat run on real order data now. Live GPS, real agents and agent-raised approvals stay behind Phase 4 flags.

We know it works when:
- Playwright at 390×844 walks the whole flow, from a scanned photo through confirm, tracking and chat (text and voice), and attaches screenshots.
- The pricing page shows exactly the seeded fee bands.
- `check:copy` passes: no "escrow", and "run"/"runs" only in allow-listed headlines.
- A test proves that no customer-facing API response contains a market name or market coordinates.

## 2. Scope

**In scope**

1. **Website**: `/`, `/how-it-works`, `/become-an-agent`, `/pricing`, `/help`, `/privacy` and `/terms`.
   - Static where possible, with SEO metadata and OG images.
   - One header and footer; the legal name comes from `NEXT_PUBLIC_COMPANY_LEGAL_NAME`.
   - The pricing page reads a public fees endpoint.
2. **App shell**:
   - full-height screens, a top bar, step dots, sticky CTAs and bottom sheets;
   - View Transitions with a fade fallback;
   - skeletons, optimistic UI and haptics;
   - safe areas, installable, and a 430 px column on wide screens.
3. **App flow**: `/order` (list, scan, attach, voice, items, note for agent) → `/order/location` → `/order/agent` → confirm sheet (`/order/agent?confirm=1`) → `/o/{token}` (tracking, Items sheet) and `/o/{token}/chat`.
   - The draft lives in localStorage.
4. **No customer-facing markets or areas** (web, API and WhatsApp).
   - The Phase 2 responses that expose markets are removed: `public/config.markets`, the `locations/resolve` market list, `order.market`, the home "markets map", and the WhatsApp market list and market name in the quote.
5. **Automatic matching**:
   - `GET /v1/orders/current/agents` ranks candidates by d(agent → their nearest active market) + d(market → pin), with a hard distance cap per vehicle;
   - it returns the top 5 plus Best match, with an empty state;
   - if the pin moves more than 1 km, it matches and quotes again.
6. **Markets registry** (internal):
   - sources `seed|osm|google|admin|agent`;
   - `make import-markets` (OpenStreetMap);
   - **agent-dwell candidates**: more than 5 min outside every active market while shopping;
   - an optional server-side Google Nearby Search attaches a `place_id` only;
   - an admin verifies (types the name, sets the point).
7. **Maps**:
   - OpenFreeMap tiles, plus a **self-hosted Protomaps PMTiles fallback built now** (style swap and automatic failover);
   - our own `places` index for search and reverse lookup;
   - pin plus landmark is the primary way to set a location;
   - LocationIQ is optional and off;
   - no Google on any customer screen.
8. **Reading photos and files** with Anthropic vision (HEIC converted, PDF first 3 pages), stored as private `list_photo`, with cost logged.
9. **Quote rules**:
   - delivery from the matched market to the pin, locked;
   - market medians when there are enough recent observations;
   - an ETA formula;
   - a same-day float gate (an interface plus a closed stub until Phase 3).
10. **Purchases, approvals and fraud** (tables plus domain rules, fully tested):
    - auto-approve tolerance;
    - an expired approval means the item is skipped;
    - leaving the area needs approval;
    - speed limits per vehicle, ignoring fixes with poor accuracy.
11. **Tracking**:
    - map with the agent marker and delivery pin only;
    - states, the bottom sheet, Items sheet, money held and released, and the PIN note;
    - 10 s polling;
    - Call agent through a logging redirect.
12. **Chat**, pulled forward:
    - text, photos and **voice** messages; masking; approval cards;
    - the **note for agent** (text or voice) becomes the first message;
    - an admin "Order chats" inbox for ops until agents exist.
13. **Wording rule**:
    - "run"/"runs" only in allow-listed headlines;
    - the rule is added to `docs/wireframes/BRAND.md` ("Wording: runs");
    - `check:copy` and the backend copy test are extended, and the copy is swept everywhere.
14. **Tests**: unit, integration, website and Playwright at 390×844 with screenshots.

**Out of scope** (kept behind flags or interfaces)

- **Payment (Phase 3)**: Pay still reaches the Phase 2 "not live yet" stub.
- **The Paystack balance behind the same-day gate (Phase 3)**: the gate stub is closed.
- **Agent-side flows (Phase 4)**:
  - live agent GPS and the online/verified roster;
  - the 90 s pick timeout;
  - agents recording purchases, raising approvals and chatting from the agent PWA;
  - feeding dwell detection;
  - M1 tranche unlock.
  Phase 2.1 builds the rules, data and customer side they use.
- **Masked calling**: a future option.
- **WhatsApp photo lists**: suggested for Phase 3.

## 3. Design

### 3.1 Website vs app (routes and layouts)

```
web/app/
  (site)/                 website: server components, static, SiteHeader + SiteFooter
    layout.tsx
    page.tsx              /                 website-home (mobile) · landing.png wide layout (desktop)
    how-it-works/  become-an-agent/  pricing/  help/  privacy/  terms/
    opengraph-image.tsx   generated OG image per page (next/og)
  (app)/                  customer app: AppFrame only, never the site header/footer
    layout.tsx
    order/page.tsx        /order            1 Your list (customer-home)
    order/scan/           /order/scan       1 camera (customer-scan)
    order/items/          /order/items      1 We read your list + Note for agent (customer-items)
    order/location/       /order/location   2 Delivery spot (customer-location)
    order/agent/          /order/agent      3 Nearest agents (customer-agent); ?confirm=1 = 4 confirm sheet
    order/find/           /order/find       Find my order (kept)
    o/[token]/            /o/{token}        tracking + Items sheet
    o/[token]/chat/       /o/{token}/chat   chat
    q/[token]/            /q/{token}        WhatsApp quote link (kept, restyled into the app frame)
```

- **Step dots**: list 1 (including scan and items), location 2, agent 3, confirm 4.
- **Old Phase 2 paths** `/order/list`, `/order/choose` and `/order/review` redirect to `/order`. Links already sent (`/q/…`, `/o/…`) keep working.
- `(home)` and `(customer)` are folded into `(site)` and `(app)`.
- **Website rendering**:
  - pages are server components; the only client JS is the menu sheet;
  - the pricing data uses `"use cache"` with `cacheLife("hours")`;
  - if the API is down, the page says "See the exact fees in the app before you pay" and shows no numbers;
  - `metadataBase` comes from `NEXT_PUBLIC_SITE_URL`.
- **Desktop**:
  - home uses the `landing.png` layout with the `website-home` copy;
  - other pages use a 720 px column.
- **"Where we deliver"** (website-home) shows the Uyo service area only, with **no market dots or names**. The copy is: "Across Uyo. Your agent buys each item wherever the price is right." This follows review B; the wireframe's dots and "such as Itam and Akpan Andem" are flagged in the handoff.
- **Site components**: `SiteHeader` (wordmark, "Open the app", WhatsApp, menu), `SiteNav` (scrolling pills), `MenuSheet`, `SiteFooter`, `Eyebrow`, `NumberedSteps`, `FeeTable` and `Faq`.

### 3.2 App shell (component structure)

`components/app/`:

| Component | What it does |
| --- | --- |
| `AppFrame` | `100dvh` column. Above 480 px it centres a 430 px column on `#E9E7E0`. It adds safe-area padding and no site chrome. |
| `TopBar` | Back (44 px), title, `StepDots` (1–4), and `WhatsAppButton` top right on every app screen. |
| `StepShell` | `TopBar` + scroll body + `StickyCta` (safe-area aware, with an optional running total). |
| `BottomSheet` | `role="dialog"`, drag handle, snap points, swipe down to close (pointer velocity), Escape, a focus trap when modal. A persistent non-modal mode is used over maps. |
| `Skeleton` | Shimmer (static under reduced motion). |
| `haptics.ts` | `tap/success/warn` through `navigator.vibrate` when supported and motion is allowed. Never throws. |
| `transitions.ts` | `go(router, href, dir)` uses `document.startViewTransition` (slide-fade). Otherwise a 150 ms fade. Instant under reduced motion. |
| `useDraft()` | localStorage `runns.draft.v2`, in try/catch, falling back to sessionStorage and then memory. Versioned and cleared after checkout. Back keeps everything. |
| `useDeliverySpot()` | Device location with consent, reverse-named via `/v1/places/reverse`. Shows "Delivering to … · Change". |
| `SavedPlaces` | Home, Office and named places on the device. They sync to the customer at checkout (§3.12). |
| `VoiceRecorder` | The Phase 2 Ogg/Opus recorder, with a max length per use: 120 s for the list, 60 s for the note and chat. |

- **Optimistic UI**: edits, the vehicle choice and chat sends update at once and roll back with a toast. Writes carry idempotency keys.
- **Installable**: an app manifest (`start_url /order`, standalone, brand icons, `theme_color #075E54`). `sw.js` caches static assets and the shell only, never API responses or tokens.
- **Accessibility**: 44 px targets, real labels, a visible focus ring, sheets that announce themselves, and axe on every page in Playwright.
- **WhatsApp button**: the Phase 2 `WhatsAppButton` (official logo, `aria-label="WhatsApp"`, assistant ring outside the logo) sits top right on every app screen and in the site header. The logo file still has to be placed by the founder.

### 3.3 Maps

**Wrapper** (`components/map/`, client-only, lazy-loaded):

- **`MapView`**: one MapLibre instance with a vendored worker.
  - The style is `NEXT_PUBLIC_MAP_STYLE_URL` (default OpenFreeMap).
  - On a style or tile load error it **fails over automatically** to `NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL` (the self-hosted Protomaps style in the public R2 bucket).
  - If WebGL fails too, it shows a static card with the address text.
- **`CentrePinPicker`** (customer-location):
  - a fixed centre pin; the customer drags the map;
  - `moveend` is debounced 400 ms and triggers the zone check and the "N agents near this spot · nearest 0.6 km away" line;
  - search (our `places`) and locate-me.
- **`NearbyMiniMap`** (customer-agent): the customer pin, the agent dots and a service circle, with the caption "Only agents close enough to serve you". It shows no market and no place label.
- **`TrackingMap`** (customer-tracking):
  - shows **only the agent marker and the delivery pin**, with a dashed line between them as in the wireframe;
  - no purchase stops, no route between stops, no market pins;
  - "Finding your agent" shows a pulse on the delivery pin, never on a market;
  - the agent marker shows from the start of shopping to delivery (rule 20 as amended, Q14), with no market label.

**Provider choice** (checked 2026-12-02):

| Need | Option | Cost | Limits | Uyo coverage | Verdict |
| --- | --- | --- | --- | --- | --- |
| Tiles | **OpenFreeMap** | Free, no key | No published quota, no SLA | OpenStreetMap, 6,562 road segments in the Uyo box | **Primary** |
| Tiles | **Protomaps PMTiles extract of Uyo, self-hosted** | $0 (one static file of a few MB, plus style, glyphs and sprites vendored) | Ours | Same OpenStreetMap data | **Fallback, built now** |
| Tiles | MapTiler Cloud free | Free only for non-commercial use and R&D; commercial needs a paid plan (Flex about $25/month) | About 5k sessions or 100k requests a month | OpenStreetMap | No (licence) |
| Search | Public Nominatim | Free | 1 request/s, no autocomplete | Only 209 named road segments and 3 named places | No |
| Search | LocationIQ free | Free with a link; limited commercial use | 5,000/day, 2/s | Same thin names | Optional, `GEOCODER_PROVIDER=off` by default |
| Search | Google Places | Paid per request | — | Best | **Never on a customer screen** |
| Search and reverse | **Our own `places` index** (pg_trgm) | $0 per request | None | Grows as admins add landmarks | **Primary** |

**Protomaps fallback build**:
- `make map-tiles` runs the `pmtiles extract` CLI on the public Protomaps daily build for the Uyo bbox (7.85–8.00 E, 4.97–5.10 N, zooms 0–15). It writes `uyo.pmtiles`.
- It also writes a style generated with `@protomaps/basemaps` (light flavour, Runns colours) and vendors the glyphs and sprites, so nothing is fetched from a third party at runtime.
- The browser registers the `pmtiles` protocol (`pmtiles` npm, BSD) and reads the file with HTTP range requests.
- **Hosting** (Q13): a separate public R2 bucket `runns-map` that holds only the map files (rule 21 amended). `make map-upload` sends `uyo.pmtiles`, the style, glyphs and sprites there with CORS for the web origin. `NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL` points to its `style.json`.
- Switching to it permanently is a one-env change: set `NEXT_PUBLIC_MAP_STYLE_URL` to the same style URL.

### 3.4 Markets registry (internal only)

- **What OpenStreetMap has today** (checked): one unnamed marketplace in Uyo. The two seeded markets stay active (`source=seed`).
- **`make import-markets`**: OpenStreetMap candidates → `pending`.
- **Agent dwell** (`source=agent`):
  - when an agent on an order in `shopping` stays more than `markets.dwell_minutes` (5) within `markets.dwell_radius_m` (75) of one spot, with every fix's accuracy ≤ 50 m and outside every active market's radius, a `pending` market is created at the centroid of those fixes;
  - skipped if a pending or rejected candidate already lies within `markets.default_radius_m`;
  - the detector is a pure function over position samples plus a job. Phase 4 feeds it from agent GPS; Phase 2.1 tests it with synthetic tracks.
- **Optional Google Nearby Search** (server-side only, `GOOGLE_PLACES_API_KEY`, off by default):
  - for an agent-dwell candidate, at most 1 call per agent per `markets.google_lookup_interval_minutes` (15), counted in `rate_limits`;
  - field mask `places.id` only;
  - we store **only the `place_id`**: no Google name and no coordinates;
  - the admin types the name and sets the point when verifying.
  - This settles Q2 of the first draft.
- **Admin Markets page**: pending, active and rejected tabs, a map, **Verify** (name, point and radius set by the admin) and **Reject**. Only active markets are used.
- **Where markets are used**: matching, pricing basis, ETA, purchase tagging, fraud checks and the agent PWA. **Never in a customer response.** A contract test walks every customer-facing route's response schema and asserts there is no `market` field, and a response scan asserts no seeded market name or point appears.

### 3.5 Your list (customer-home, -scan, -items)

- **/order**:
  - headline "Your market *runs*, done for you" (`<Slang>`), the "Delivering to … · Change" card (or "Set delivery spot" if none yet), a lined textarea;
  - **Scan list**, **Attach file** and **Voice note**;
  - "Popular near you this week" chips: items with the most recent observations at active markets within `popular.radius_m` of the spot, else Uyo-wide. Item names only;
  - **Read my list**.
- **Scan** (`/order/scan`): `getUserMedia` with the rear camera, capture, gallery, "Type instead", and a torch where supported. If that fails, it falls back to `<input type=file accept=image/* capture=environment>`.
- **Attach file**: JPEG, PNG, WebP, HEIC/HEIF or PDF, up to 10 MB.
- **Voice note**: English only, up to 120 s, through `SpeechProvider`, as in Phase 2.
- **Image pipeline**: `POST /v1/parse/image` → job, then poll. In the worker:
  1. **Sniff by content**: JPEG, PNG, WebP, HEIC or PDF; anything else gets 415.
  2. **Normalise**:
     - HEIC → JPEG with `pillow-heif`;
     - PDF → its first 3 pages rendered at 150 dpi with `pypdfium2`;
     - rotation applied from EXIF, then EXIF stripped;
     - images over 40 MP refused before decoding.
  3. **Downscale** the long edge to `parse.image_max_edge_px` (1,568 px), JPEG quality 82.
  4. **Store** as `MediaKind.list_photo` (authenticated, `private/lists`, signed URLs ≤ 5 min). PDF and HEIC originals are not kept, only the JPEG pages.
  5. **Read** with `ParserProvider.read_image(images) -> ReadResult(lines, confidence)`. Only the images and a fixed instruction are sent; the instruction says to ignore names, phone numbers and addresses. Lines that look like phone or bank numbers are dropped by the chat masker.
  6. **Match** the lines rules-first, with the LLM fallback for unmatched lines.
  7. **Low confidence** (below 0.6, or no items): "We couldn't read this clearly", with **Retake** or **Type it instead**.
- **/order/items**:
  - a success banner;
  - editable cards (Spend up to / Quantity, value and estimate);
  - unpriced items flagged, each with a required max-spend field;
  - **Add an item**;
  - swipe left to delete, plus a visible × button;
  - **Note for agent** (§3.11);
  - a budget sheet with the ₦5,000 minimum;
  - **Set delivery location**.

### 3.6 Delivery spot (customer-location, step 2)

- The `CentrePinPicker`, search, locate-me and the persistent sheet showing:
  - the place name;
  - "N agents near this spot · nearest 0.6 km away", from a light count call;
  - Home, Office and + Save place;
  - the landmark;
  - the delivery time chips;
  - **Choose your agent**.
- **Zone check** as in Phase 2. Outside the zone: "We don't deliver there yet", with the lead capture.
- **Delivery time chips**: same-day first only when the float gate passes; otherwise next-day slots.
- **No agents near this spot**: the line says "No agent near you yet", and the button still continues to the agent step, where the empty state offers WhatsApp and **Notify me**.

### 3.7 Nearest agents (customer-agent, step 3) and matching

**Vehicle tiles** (Walker, Bicycle, Motorbike; cheapest first, see `docs/specs/phase-2.3-vehicle-fees.md`):
- "from ₦X" is the full fees for a delivery from the **nearest active market to the pin**.
- A vehicle is hidden when the trip rules forbid it (`market.vehicle_rules`: weight, or distance beyond the vehicle's cap).

**Matching** (`app/dispatch/matching.py`, pure plus a repository):
- **Candidates**: `AgentDirectory.candidates(pin, vehicle)` returns online, verified agents whose vehicle is allowed for the trip.
  - Phase 2.1's directory is the `[SAMPLE]` stub: deterministic sample agents placed around the seeded markets, marked Sample.
  - Phase 4 replaces it with live presence.
- **Score per candidate**:
  - `score = road(agent → agent's nearest active market) + road(that market → pin)`;
  - `road(x) = haversine(x) × geo.road_factor_bp`.
- **Hard cap** `agents.max_km.{walker: 3, bicycle: 12, motorbike: 12}` (bicycle was 6 until Phase 2.3), applied to the score. Candidates beyond the cap are **never returned**.
- **Order**: by score, then rating, then completed orders. The response is **Best match** (the top candidate) plus the top 5 cards.
- **Card**: initials or photo, rating, "212 orders", "0.6 km away" (agent to pin, road), and one badge. **No market and no phone number.**
- **Header**: "6 agents near you · ~35 min to you" (ETA of Best match). The `NearbyMiniMap` sits above.
- **Empty**: "No agent near you yet", with the `WhatsAppButton` and **Notify me** (phone → `leads`, `reason=no_agent`, the pin rounded to 3 decimals).
- **Lock**:
  - when the customer picks Best match or an agent, the system sets `orders.area_point`, `area_radius_m` (`agents.area_radius_m`, 1,000) and `area_market_id` from **that agent's nearest active market**, logs `area_set`, and re-quotes;
  - fee and ETA then come from that market.
  - Best match is stored as `agent_preference.kind=best_match` with the matched agent ref. A pick that declines or times out (Phase 4, 90 s) falls back to best match.
- **Re-match**: if the pin moves more than `agents.rematch_distance_m` (1,000) after matching, the next `GET …/agents` matches again, the order re-quotes, and the app shows the new total.
- **Vehicle-change sheet** (moved here from location): if the pin and the chosen vehicle no longer fit (cap or rules), a sheet offers the next allowed vehicle with its fee.
- **Sticky**: "Best match · Bicycle · ₦2,290", "The nearest top-rated agent. They shop at the markets closest to them.", then **Review and pay**.

### 3.8 Confirm (customer-confirm, step 4)

A modal `BottomSheet` at `/order/agent?confirm=1` (Back closes it) holding:
- **Tiles**: List, Agent (Best match · Bicycle), Deliver to (place, landmark · slot).
- **Total**: "Shopping ₦… + fees ₦…" and the total, which expands into the breakdown.
- **Held-safe note**: "Your money is held safe. The agent gets it in parts as they shop, each part backed by a photo and price you can see. Anything not spent comes back to you." (review I).
- **Phone and code**: `+234`, then a 6-box code driven by one hidden `autocomplete="one-time-code"` input. Paste is supported.
- **Footer**: "Resend in 0:42 · privacy notice", then **Pay ₦…**.

Pay runs the Phase 2 checkout (OTP → `awaiting_payment` → payment stub). Then:
- the note for agent is saved as the first chat message;
- saved places are synced;
- the draft is cleared;
- the app opens `/o/{token}`.

### 3.9 Quote rules

- **Delivery fee**: road distance from `area_market_id`'s point to the pin, priced by vehicle band.
  - Before an agent is picked, "from" fees use the nearest active market to the pin.
  - It is locked in the quote, and changes only after an approved `leave_area`.
- **Shopping estimate per item**:
  - the median at `area_market_id` when there are ≥ `quote.min_market_observations` (3) in `pricing.index_window_days`;
  - else the Uyo-wide median;
  - plus the buffer.
  - The quote stores each item's basis.
- **ETA**: agent → market travel + `eta.shopping_minutes_base` (20) + market → pin travel at `eta.speed_kmh.{vehicle}` (walker 12, bicycle 14, motorbike 25), rounded to 5 min.
  - Shown as "~35 min to you" and "~45 min to your gate".
- **Same-day**:
  - `FloatGate.allows_same_day(total)`: open commitments + total ≤ available − `float.safety_margin_kobo`;
  - `orders.same_day_enabled` stays the master switch;
  - 2.1 ships `ClosedFloatGate`; the logic is tested with a fake balance.
- **Unit economics** (rule 17): re-run over near and far pins for all three vehicles; every order lands at ₦200 ± ₦10.

### 3.10 Purchases, approvals and fraud (rules now, agent screens in Phase 4)

**Purchases** record:
- photo, price, quantity;
- GPS point and accuracy, and the time;
- `market_id` if inside an active market's radius, else `place_kind=shop`;
- the approval, if any.

**Approvals** (`order_approvals`):
- **Kinds**: `leave_area` ("Crayfish isn't here, can I go further? +₦200 delivery". It names no market), `price_over`, `quantity_change`, `substitute`.
- **Auto tolerance**: a price or quantity delta with |delta| ≤ min(`approvals.auto_tolerance_bp` 500 (5%) of the item's quoted amount, `approvals.auto_tolerance_cap_kobo` 20,000 (₦200)) is **auto-approved**. The chat gets a system notice ("Tomatoes cost ₦100 more than estimated. Approved automatically (within 5% / ₦200).").
- **Above tolerance**: the customer decides (tracking banner, Items sheet or the chat card), within `approvals.ttl_minutes` (10).
- **Expiry**: the approval becomes `expired`, the **item is skipped**, and its money **stays held for the refund**. The agent may never buy without approval; a purchase linked to an expired or declined approval is rejected.
- **Leaving the area**: a purchase outside `area_point` + `area_radius_m` without an approved `leave_area` is rejected and flagged. The delivery fee changes only through an approved `leave_area`.
- **Decisions** take the order row lock (the same helper as `transition`) and write `approval_decided`.

**Fraud flags** (`order_flags`, admin review):
- `outside_area_unapproved`;
- `outside_service_area` (point not in an active zone);
- `impossible_speed`: between consecutive points, speed > `fraud.max_speed_kmh.{walker: 15, bicycle: 30, motorbike: 70}`.

Points with `accuracy_m` > `fraud.max_accuracy_m` (50) are **ignored** for all checks. Each flag stores its evidence.

**M1** (documented for Phase 3/4, not built): the first tranche unlocks on a selfie plus agent GPS inside the shopping area (`area_point` + radius), capped by tier. Later tranches unlock only from approved purchases.

### 3.11 Chat, note for agent and voice

- **`order_messages`**: `order_id`, `sender_role` (`customer|agent|ops|system`), `sender_id`, `kind` (`text|photo|voice|approval|notice`), `body`, `media_public_id`, `duration_ms`, `client_id` (idempotency), `masked`, `created_at`, `read_at`.
- **`order_messages_raw`**: the masked originals (admin only, dispute evidence).
- **Note for agent** (items step):
  - text (up to 500 chars) or voice (up to 60 s, Ogg/Opus);
  - it is held on the draft order;
  - when the order is placed (checkout succeeds) it becomes the **first** `order_messages` row (`sender_role=customer`);
  - voice notes here and in chat are `MediaKind.chat_voice` (authenticated, `private/chat`, signed ≤ 15 min, default 5) and are **not transcribed**;
  - this is separate from the list voice note, which is still parsed.
- **Masking**, both directions, on write:
  - phone numbers (all common Nigerian formats), 10-digit account numbers and payment requests become "•••", with the note "For your safety we hid a number. Pay only through Runns.";
  - false positives are avoided for prices and quantities;
  - voice can't be masked. It is kept as evidence, and the chat shows a standing line: "Never share bank details or pay anyone directly".
- **Retention**: masked originals, chat photos and voice are kept `chat.retention_days` (180), then pruned by the daily maintenance task. Anything attached to an open dispute or flag is kept until it is resolved.
- **Features**: quick replies, photo messages (`chat_photo`), voice messages, approval cards inline, 10 s polling.
- **Until Phase 4**: messages go to ops. The admin **Order chats** inbox (unread first, the thread, then reply) shows the header "Runns support".

### 3.12 WhatsApp flow changes

- **Welcome**: no market list. "Welcome to Runns 👋 Send your market list (type it or send a voice note in English) and your location pin. We'll find the nearest agent to you."
- There is no "area by text".
- **Matching**: automatic Best match on the pin, with the same `agents` service.
- **The quote names no market**: "Your list (12 items) · delivery to your pin, 1.9 km" with the vehicle options.
- The budget stays at **6 customer messages per order**, with a test that asserts it.
- Templates follow the wording rule.

### 3.13 Wording rule

- **Allow-list** (`web/copy-allowlist.json`, also read by the backend test): "Your market runs, done for you" and "Send market runs to family in Uyo".
- **`check:copy`** walks `.ts`/`.tsx` with the TypeScript compiler API. It inspects string literals, template text and JSX text, and fails on `\bruns?\b` outside the allow-list. Identifiers and comments are ignored, and "Runns" never matches.
- **Backend** `test_copy.py` (renamed from `test_copy_escrow.py`) applies the same rule with `ast` to the strings in user-facing modules.
- **Sweep**: website, app, agent PWA, admin and WhatsApp templates ("Market shopping", "My orders", "212 orders", "Same-day delivery is coming soon").
- **BRAND.md** gets a "Wording: runs" section (review I).

### Data model changes

One migration, `20261203_0007_customer_app.py`, with a downgrade.

| Table | Change |
| --- | --- |
| `markets` | Add `point` (GiST), `radius_m` (default 150), `source` (`seed\|osm\|google\|admin\|agent`), `external_ref` (OpenStreetMap id or Google `place_id`), `status` (`pending\|active\|rejected`), `verified_by`, `verified_at`. Backfill the seeded two: centroid point, `seed`, `active`. `geofence` becomes nullable. `is_active` → `status`. |
| `places` (new) | `name`, `kind` (`road\|area\|landmark`), `point`, `source`, `external_ref`, trigram index on the name, `is_active`. Customer search and reverse lookup; markets are never in it. |
| `orders` | Add `area_point`, `area_radius_m`, `area_market_id` (FK markets), `matched_at`, `matched_point` (pin at match time, for re-match), `agent_note`, `agent_note_media_public_id`. `market_choice` is deprecated (kept, no longer written). `market_id` = `area_market_id` (pricing basis). |
| `order_quotes` | Add `eta_minutes` and `price_basis` (JSONB). |
| `order_purchases` (new) | `order_id`, `order_item_id`, `price_kobo bigint`, `quantity_milli`, `photo_public_id`, `point`, `accuracy_m`, `market_id`, `place_kind`, `approval_id`, `recorded_at`, `recorded_by`. |
| `order_approvals` (new) | `order_id`, `kind`, `order_item_id`, `delta_kobo bigint`, `payload`, `status` (`pending\|approved\|auto_approved\|declined\|expired`), `expires_at`, `decided_at`, `decided_by`. |
| `order_flags` (new) | `order_id`, `kind`, `evidence`, `status` (`open\|cleared\|confirmed`), `reviewed_by`, `reviewed_at`, `created_at`. |
| `order_messages`, `order_messages_raw` (new) | As in §3.11; index `(order_id, id)`. |
| `customer_places` (new) | `customer_id`, `label`, `point`, `landmark`, `updated_at`; unique `(customer_id, label)`; at most 10. |
| `parse_jobs` | Add `media_public_ids text[]` and `source_kind` (`text\|voice\|image\|pdf`). |
| `ai_usage` | `kind` value `vision`. |
| `leads` | Add `reason` (`out_of_zone\|no_agent`). |
| `MediaKind` | `list_photo` (image, `private/lists`), `chat_photo` (image, `private/chat`), `chat_voice` (video/Ogg-Opus, `private/chat`). All authenticated. |
| `order_events` | New events: `area_set`, `rematched`, `call_started`, `approval_decided`, `approval_expired`, `item_skipped`, `message_flagged`. |

**Saved places** sync at checkout: the request carries the device's places; after the OTP the server upserts them on the customer and returns the full list. No new login.

### API

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/v1/public/config` | public | **`markets` removed** |
| GET | `/v1/public/fees` | public | Fee bands, a worked example and `prelaunch_notice` |
| GET | `/v1/public/popular?lat&lng` | public | Popular item names near the spot |
| POST | `/v1/locations/resolve` | public | `{in_zone}` only (**market list removed**) |
| GET | `/v1/places/search?q&lat&lng`, `/v1/places/reverse?lat&lng` | public, rate-limited | Our `places` index (+ LocationIQ when enabled) |
| POST | `/v1/parse/image` | public, rate-limited | Image or PDF → job token |
| PATCH | `/v1/orders/current` | draft cookie | + `agent_note`, `slot`, `delivery`; **no `shopping_area`** |
| POST/DELETE | `/v1/orders/current/note-voice` | draft cookie | Note-for-agent voice (≤ 60 s) |
| GET | `/v1/orders/current/nearby?lat&lng` | draft cookie | `{count, nearest_m}` for the location sheet |
| GET | `/v1/orders/current/vehicles` | draft cookie | Allowed vehicles with "from" fees |
| GET | `/v1/orders/current/agents?vehicle=` | draft cookie | `{best_match, agents[≤5], count, eta_minutes}` or the empty state; runs matching and re-matching |
| PATCH | `/v1/orders/current` `{agent}` | draft cookie | Pick → lock the area and re-quote |
| POST | `/v1/orders/current/checkout` | draft cookie | + `saved_places` in and out; the note becomes the first message |
| GET | `/v1/orders/by-token/{t}` and `/tracking` | order token | **No market field**; tracking payload (§3.14) |
| GET | `/v1/orders/by-token/{t}/call` | order token | Logs `call_started`, then 302 `tel:`; 409 outside the window |
| GET/POST | `/v1/orders/by-token/{t}/messages` | order token | List and send text, photo or voice |
| POST | `/v1/orders/by-token/{t}/messages/read` | order token | Mark as read |
| POST | `/v1/orders/by-token/{t}/approvals/{id}` | order token | Approve or decline |
| POST | `/v1/leads` | public | + `reason=no_agent` |
| GET/POST | `/v1/admin/order-chats…` | admin | Inbox, thread, reply |
| GET/POST | `/v1/admin/markets…` | admin | List, verify (name, point, radius), reject |
| GET/POST | `/v1/admin/order-flags…` | admin | List and review |

There is **no `/v1/areas`**. `openapi.json` and the web types are regenerated.

### 3.14 Tracking (customer-tracking)

**`/tracking` payload**:
- status pill and 4-step progress;
- the agent card (no phone, no market);
- ETA and "N of M items bought";
- money held and released (order total and ₦0 until Phase 3);
- pending approvals;
- unread count;
- the delivery pin;
- `agent_position` from the start of shopping to delivery, when `features.order_live_gps` is on.

**States now**:
- `awaiting_payment`: "Payment not live yet";
- `funded` with no agent: "Finding your agent", with a pulse on the delivery pin;
- `cancelled` and `expired`;
- later states render from the same payload.

**Polling**: every 10 s, paused while the tab is hidden.

**Call agent**:
- `<a href="/api/v1/orders/by-token/{t}/call">`;
- the window is `agent_assigned`, `shopping`, `extra_approval`, `out_for_delivery` and `arrived`, with an agent present;
- the server logs `call_started` and answers 302 `tel:`. The number is never in our HTML or JSON; the dialer shows it. Masked calling is a future option.
- Outside the window it answers 409 and the button is disabled with an explanation.

**Items sheet**: each item's status: waiting, bought (photo and price), needs your OK, auto-approved, or skipped (money kept for your refund).

### State machine / flows

- No new order statuses.
- Matching, approvals, purchases, messages and calls are side records with events.
- Approval decisions and expiry take the order row lock.
- `transition()` stays the only writer of `order.status`.
- New jobs:
  - `approvals.expire` (periodic, 1 min: expire → skip item → event);
  - `markets.detect_dwell` (on agent position batches, Phase 4 feeds it);
  - `markets.google_lookup` (optional);
  - `chat.prune`;
  - `parse.image`.

### WhatsApp messages

| Message | Category | Billed to | Count per order |
| --- | --- | --- | --- |
| Welcome (text, no market list) | service | Runns | 1 (unchanged) |
| Quote (no market name) | service | Runns | 1 (unchanged) |
| Others | unchanged from Phase 2 | | |

Customer messages per order: **6** (budget 6). Tracking and chat are web only.

### Money and ledger impact

- No journals (payment is a stub).
- Approval deltas, skipped-item refunds and auto-approved deltas are stored in kobo for Phase 3 to journal.
- Rule 17 is re-asserted with the new delivery basis.

### Screens

The wireframes used are listed at the top. Gaps, built in the same style and listed in the handoff:
- the agent empty state;
- the vehicle-change sheet;
- "We couldn't read this clearly";
- the Items sheet;
- the note-for-agent sheet;
- voice bubbles in chat;
- the "Runns support" header;
- admin Order chats, Markets and Flags;
- `/terms`.

Deviations:
- the website "Where we deliver" has no market dots or names (review B);
- the tracking line runs from the agent to the pin only (review D).

### Configuration

**New `settings`** (seeded and editable):
- `markets.*`: `default_radius_m` 150, `dwell_minutes` 5, `dwell_radius_m` 75, `google_lookup_interval_minutes` 15
- `agents.*`:
  - `max_km` `{walker: 3, bicycle: 12, motorbike: 12}`
  - `area_radius_m` 1000
  - `rematch_distance_m` 1000
  - `max_cards` 5
  - `pick_timeout_seconds` 90
- `popular.*`: `radius_m` 3000, `count` 5
- `quote.min_market_observations` 3
- `eta.*`: `speed_kmh` `{walker: 12, bicycle: 14, motorbike: 25}`, `shopping_minutes_base` 20
- `float.safety_margin_kobo` 2,000,000
- `approvals.*`: `ttl_minutes` 10, `auto_tolerance_bp` 500, `auto_tolerance_cap_kobo` 20,000
- `fraud.*`: `max_speed_kmh` `{walker: 15, bicycle: 30, motorbike: 70}`, `max_accuracy_m` 50
- `parse.*`: `image_max_edge_px` 1568, `pdf_max_pages` 3, `image_min_confidence` 0.6, `max_upload_bytes` 10 MB
- `voice.*`: `note_max_seconds` 60, `chat_max_seconds` 60
- `tracking.poll_seconds` 10
- `chat.*`: `poll_seconds` 10, `retention_days` 180
- `customers.max_saved_places` 10
- `site.fees_may_change` true
- `features.*`:
  - `order_live_gps` false
  - `order_real_agents` false
  - `order_agent_approvals` false
  - `order_chat` true
  - `order_live_purchases` false

**New env**:
- web:
  - `NEXT_PUBLIC_COMPANY_LEGAL_NAME`
  - `NEXT_PUBLIC_SITE_URL`
  - `NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL` (the `style.json` in the public R2 map bucket; unset = no fallback)
- API, optional:
  - `GOOGLE_PLACES_API_KEY` (server-side market candidates only)
  - `GEOCODER_PROVIDER` (`off`)
  - `LOCATIONIQ_API_KEY`

All of them are documented in `.env.example`, `render.yaml` (`sync: false`) and `deploy/vercel/README.md`.

**New dependencies**:
- API: `pillow`, `pillow-heif`, `pypdfium2`;
- web: `pmtiles`, `@protomaps/basemaps`;
- tooling: the `pmtiles` CLI (only in `make map-tiles`, not at runtime).

### Vision cost per list

Model `claude-haiku-5-5` at $0.10 per million input tokens and $0.50 per million output. A ≤ 1,568 px image is about 2,500 tokens.

| Input | In | Out | USD | ₦ at 1,600/$ |
| --- | --- | --- | --- | --- |
| One photo | ≈ 4,500 | ≈ 600 | ≈ $0.00075 | **≈ ₦1.2** |
| PDF, 3 pages | ≈ 9,500 | ≈ 900 | ≈ $0.0014 | **≈ ₦2.3** |
| Photo + LLM fallback | | | | **≈ ₦2–4** |

All within the ₦30 per order AI budget. Each read is logged to `ai_usage` (`kind=vision`); the handoff reports the average and p95.

## 4. Acceptance criteria

- [ ] **Website**: pages render server-side with metadata and OG images, one header and footer (legal name from env), every CTA goes to `/order`, mobile-first, desktop landing layout. No market names or dots anywhere on the site.
- [ ] **Pricing page**: its bands equal the seeded `fee_rules` (test), with "Fees may change before launch" while the setting is true.
- [ ] **App shell**: no site chrome; a 430 px column above 480 px; safe areas, 44 px targets, visible focus, reduced motion respected, installable.
- [ ] **Flow** at 390×844: list → location → agent → confirm (`/order/agent?confirm=1`) → `/o/{token}`. Step dots 1–4. Back keeps everything. The draft survives a reload.
- [ ] **No markets for customers**: no market name, location or area anywhere in the customer UI, API (contract test plus a response scan) or WhatsApp messages. No area chips or search and no `/v1/areas`.
- [ ] **Matching**:
  - candidates ranked by agent→market + market→pin road distance, beyond the per-vehicle cap never returned;
  - Best match plus top 5;
  - cards show "X km away" (agent to pin);
  - empty state with WhatsApp and Notify me;
  - the pick locks the area, fee and ETA;
  - moving the pin more than 1 km re-matches and re-quotes.
- [ ] **Vehicles**: "from" fees use the nearest active market to the pin; forbidden vehicles are hidden; the vehicle-change sheet is on the agent step.
- [ ] **Markets registry**: import → pending; agent dwell > 5 min outside every active market → pending (synthetic test); the optional Google lookup is rate-limited and stores `place_id` only; admin verify sets name, point and radius.
- [ ] **Maps**:
  - OpenFreeMap primary;
  - the Protomaps fallback is built and loads automatically when OpenFreeMap fails (Playwright: OpenFreeMap blocked → fallback style rendered);
  - search and reverse use our `places`;
  - no Google on customer screens;
  - the tracking map shows the agent marker and delivery pin only.
- [ ] **Photo and file lists**: read via vision, downscaled to ≤ 1,568 px, EXIF stripped, stored as `list_photo`, matched rules-first, with a low-confidence fallback and the cost logged.
- [ ] **Items step**: toggle, estimate, unpriced max-spend, add, swipe plus visible delete, budget sheet with the minimum, note for agent (text or voice ≤ 60 s).
- [ ] **Note for agent**: stored as the first chat message when the order is placed. Chat supports voice (`chat_voice`, signed ≤ 15 min, no transcription, kept 180 days).
- [ ] **Location**: centre pin, search, locate-me, saved places (device, then customer after OTP), landmark, slots (same-day only when the gate passes), zone check, nearby count.
- [ ] **Confirm sheet**: tiles, expandable breakdown, the held-safe text from §3.8, phone, 6-box OTP with paste, Pay (stub), then tracking.
- [ ] **Quote**: delivery from the matched market, locked; market medians at ≥ 3 observations, else Uyo-wide plus buffer; the ETA formula; the same-day float gate (closed stub); rule 17 still holds.
- [ ] **Approvals**: auto-approved when within min(5%, ₦200), with a chat notice; otherwise ask; on expiry the item is skipped, its money stays held, and a purchase without approval is rejected.
- [ ] **Fraud flags**: outside the area without approval, outside the service area, speed over the per-vehicle limit; fixes with accuracy > 50 m ignored.
- [ ] **Tracking**: states, status pill, approval banner, sheet (progress, Chat with unread count, Call agent logged and window-gated with the number never in HTML or JSON, Items x/y, held and released, PIN note), 10 s polling.
- [ ] **Chat**: send and receive with ops through the admin inbox; quick replies, photos, voice and approval cards; masking both ways; originals kept.
- [ ] **Wording**: the BRAND.md section exists, `check:copy` and the backend copy test enforce the allow-list, and the sweep is done.
- [ ] **WhatsApp**: no market question or name; customer messages per order still 6 (test).
- [ ] **CLAUDE.md**: rules 20 and 21 are amended as the founder decided (Q13, Q14).
- [ ] **Done**: lint, types and tests green; migration with downgrade; OpenAPI and types regenerated; CHANGELOG; handoff; PR into `dev` with CI green.

## 5. Test plan

**Backend unit**
- **Matching**:
  - score maths, per-vehicle caps (just inside, just outside);
  - ordering ties;
  - Best match;
  - empty;
  - re-match at 999 m vs 1,001 m;
  - lock sets `area_*` from the chosen agent's market.
- **Quote basis**:
  - the fee is lower when the matched market is closer;
  - medians at 2 vs 3 observations;
  - ETA.
- **Approvals**:
  - auto tolerance at the 5% and ₦200 boundaries (both sides);
  - expiry → skipped plus money held;
  - a purchase without approval is rejected;
  - leaving the area needs approval.
- **Fraud**:
  - speed per vehicle at the boundary;
  - accuracy > 50 m ignored;
  - outside the service area.
- **Dwell detector**:
  - 4:59 vs 5:01;
  - inside vs outside an active market;
  - an existing candidate nearby;
  - poor accuracy.
- **Google lookup**: rate limit; stores `place_id` only (fake transport).
- **Image pipeline**: HEIC, PDF pages, EXIF stripped, 1,568 px, the 40 MP and 10 MB limits, 415.
- **Vision provider**: fake transport, cost in kobo.
- **Chat masking**: phones, accounts, payment phrases, no false positives on prices or units.
- **Call window**.
- **Same-day float gate**.
- **WhatsApp**: no market question, no market name in the quote, budget still 6.
- **Copy rule**.

**Backend integration** (real Postgres)
- migration up and down;
- `import-markets` against a recorded Overpass fixture → verify → active;
- places search and reverse;
- `/v1/public/fees` = seed;
- **no-market contract test and response scan** over every customer route;
- agents endpoint end to end with the sample directory;
- checkout puts the note first;
- messages (text, photo, voice; idempotent);
- approval decision under the lock and the expiry job;
- admin chats, markets and flags.

**Web unit** (vitest)
- `useDraft` (corrupt storage, quota);
- sheet swipe maths;
- OTP paste;
- transitions fallback;
- map failover;
- the copy-allowlist parser.

**Playwright 390×844** (mocked API, screenshots attached)
- scan with a fixture image (fake camera) and attach a PDF;
- note for agent (text and voice);
- location, then agents (near vs far pin: the fee is lower when closer; empty state);
- vehicle switch on a far pin;
- re-match after moving the pin;
- confirm with a pasted code;
- tracking states;
- chat send and receive including voice;
- map fallback when OpenFreeMap is blocked;
- axe on every screen;
- a reduced-motion run.

**Website Playwright**
- every page renders and links to `/order`;
- the pricing page equals the seeded bands;
- desktop 1440;
- no market names on any page.

**Manual (sandbox)**
- camera scan on Android Chrome and iOS Safari;
- install to home screen;
- the Call agent dialer hand-off;
- a 3G Lighthouse on `/` (LCP < 2.5 s);
- the vision cost average and p95 over 20 real photos.

## 6. Risks and open questions

All first-draft defaults were accepted by the founder unless changed by review A–I.

1. **OpenStreetMap barely knows Uyo's markets.** The seeded two stay; import, agent-dwell candidates and admin entries fill the gaps.
2. **Google terms**: settled by review E. Only `place_id` is stored, server-side only.
3. **The dialer shows the agent's number** during a call. Accepted until masked calling.
4. **`landing.png` copy is out of date**: its layout is used with the `website-home` copy. The family band reads "Send market runs to family in Uyo", with the CTA "Start an order".
5. **Held-safe wording**: §3.8 text (review I).
6. **`/terms`**: a placeholder with `[LEGAL]` markers.
7. **Same-day** stays hidden until Phase 3 (float gate closed, master switch off).
8. **WhatsApp photo lists**: Phase 3 suggestion.
9. **"runs" headline styling**: `<Slang>`.
10. **BRAND.md**: section added (review I).
11. **Image work on 512 MB**: a 40 MP guard, a `parse_media` queue with concurrency 1, pages rendered one at a time, `/tmp` only.
12. **View Transitions**: older phones get the fade.
13. **Hosting the PMTiles file**: decided by the founder on 2026-12-03. It goes in a **separate public R2 bucket** (`runns-map`, map files only; the database-backup bucket stays private). CLAUDE.md rule 21 is amended to allow this. `make map-tiles` builds the files; `make map-upload` pushes them with the existing R2 credentials. The public URL is set in `NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL`.
14. **The agent marker while shopping**: decided by the founder on 2026-12-03. The live agent marker shows from the start of shopping to delivery, as in the wireframe. CLAUDE.md rule 20 is amended to allow this. The map never labels a market, and no purchase stops or market pins are drawn.
15. **Walker speed limit 15 km/h**: a walker who takes a keke between shops will raise `impossible_speed` flags. Flags are for review only and block nothing, so this is acceptable; tune `fraud.max_speed_kmh.walker` from real data.
16. **Ops must watch the chat inbox** until Phase 4. The admin Overview shows an unread count.

## 7. Estimate

Large, about 11 working days, in this order:

1. Migration and models, `make import-markets`, admin Markets and Flags, dwell detector, optional Google lookup.
2. Matching (`dispatch/matching.py`, sample directory), quote rules, float gate, rule 17 re-run.
3. Removing markets from customer responses (+ the no-market contract test), WhatsApp changes.
4. Image and PDF reading, golden photos, cost logging.
5. Public and app endpoints: fees, popular, places, nearby, vehicles, agents, tracking, call, messages (text, photo, voice), approvals with tolerance and expiry. Then OpenAPI and types.
6. Wording rule (BRAND.md, `check:copy` AST, backend test) and the sweep.
7. Maps: Protomaps fallback build, failover, `NearbyMiniMap`, `TrackingMap`.
8. Website: layout, pages, OG images, pricing.
9. App shell: frame, bars, sheets, transitions, haptics, draft, manifest.
10. App screens: list, scan, items and note, location, agent, confirm. Then tracking, Items sheet, chat (voice), admin Order chats.
11. Playwright with screenshots, website tests, docs, handoff, PR.
