# Phase 2.1 spec · Customer app redesign + website

Status: **Draft, waiting for founder approval**
Phase prompt: 2026-12-02 ("PHASE 2.1 · CUSTOMER APP REDESIGN + WEBSITE")
Branch: `feat/phase-2.1-customer-app` → `dev`
Inputs read: CLAUDE.md, `docs/specs/phase-2-ordering-core.md`, `docs/handoff/phase-2-handoff.md`, `docs/wireframes/` from `dev` at `be8ccb5` (PR #24): README, BRAND.md, png and html of customer-home, -scan, -items, -agent, -location, -confirm, -tracking, -chat, website-home, -how-it-works, -become-an-agent, -pricing, -help, and landing.

## 1. Goal

The customer side becomes two separate things:

- **A phone app at `/order`.** It looks and feels native and follows the eight customer wireframes: list → items → agent → location → confirm → tracking and chat.
- **A fast, server-rendered website at `/`.** Five pages (home, how it works, become an agent, pricing, help), with one site header and footer, sending every "Open the app" and "Start an order" button to `/order`.

Customers never pick a market. Their location comes first. Agents shop wherever the price is right inside the order's **shopping area**, and the delivery fee is fixed at quote time. Tracking and chat run on real order data now. Live GPS, real agents and agent-created approvals stay behind Phase 4 flags.

We know it works when:

- Playwright at 390×844 walks the whole flow, from a scanned photo through confirm, tracking and chat, and attaches screenshots.
- The pricing page shows exactly the seeded fee bands.
- `check:copy` passes. It allows no "escrow", and "run"/"runs" only in the allow-listed headlines.

## 2. Scope

**In scope**

1. **Website** (`/`, `/how-it-works`, `/become-an-agent`, `/pricing`, `/help`, `/privacy`, `/terms`):
   - static where possible, with SEO metadata and Open Graph images;
   - one site header (wordmark, "Open the app", WhatsApp icon, menu) and one site footer, with the legal name from `NEXT_PUBLIC_COMPANY_LEGAL_NAME`;
   - the pricing page reads a new public fees endpoint.
2. **App shell:**
   - full-height screens, a top bar, step dots, sticky bottom CTAs and bottom sheets;
   - View Transitions with a fade fallback, skeleton loaders, optimistic updates, haptics, safe-area insets, an installable manifest, and a 430 px column on wide screens.
3. **App screens:** list (+ scan, attach, voice) → items → agent → location → confirm sheet → `/o/{token}` tracking, `/o/{token}/chat` and the Items sheet. The draft is kept in localStorage.
4. **No market picking**, on the web and in WhatsApp:
   - a `markets` registry (point, radius, source, verified), filled by `make import-markets` (OpenStreetMap, with an optional one-time Google Places import behind a key);
   - an admin verifies each market before it goes active.
5. **Reading photos and files:**
   - `ParserProvider` gains image input (Anthropic vision, the same `PARSER_MODEL`);
   - HEIC is converted and PDFs are rendered to images (first 3 pages) on the server;
   - the original is stored privately as `MediaKind.list_photo`;
   - each read's cost is logged.
6. **Shopping area and quote rules:**
   - the area is Near me, a chosen market or a searched place;
   - delivery is priced from the area centre and locked at quote;
   - the market's medians are used when there is enough data;
   - an ETA formula;
   - a same-day float gate (an interface plus a closed stub until Phase 3).
7. **Purchase, approval and fraud model** (tables plus domain logic, tested). These are the rules Phase 4 agent flows will call:
   - leaving the area needs approval;
   - price or quantity changes need approval;
   - GPS on each purchase;
   - fraud flags.
8. **Tracking:**
   - a full-screen map with the bottom sheet, 4-step progress, money held and released, the delivery PIN note, and the Items sheet;
   - polling every 10 s;
   - Call agent through a logging redirect.
9. **Chat**, pulled forward from Phase 4:
   - an `order_messages` table, masking, photo messages and inline approval cards;
   - polling every 10 s;
   - a minimal admin "Order chats" inbox (list + reply) for ops until agents exist.
10. **Wording rule:**
    - "run"/"runs" appear only in allow-listed headlines, everywhere (website, app, agent PWA, admin, WhatsApp templates);
    - the rule is added to `docs/wireframes/BRAND.md` (see §6, Q10: that file belongs to claude.ai);
    - `check:copy` is extended on the web, and the backend copy test is extended.
11. **Tests:**
    - unit and integration tests for every new rule;
    - Playwright at 390×844 with screenshots;
    - website render and link tests;
    - the pricing page checked against the seed.

**Out of scope** (later phases, kept behind flags or interfaces)

- Real payment (Phase 3): **Pay** still reaches the Phase 2 "Payment is not live yet" stub.
- The Paystack balance check behind the same-day gate (Phase 3): the gate's stub always says "closed", so next-day stays the default.
- Agent-side flows (Phase 4): live agent GPS, real agent matching, the 90 s pick timeout, agents recording purchases, raising approvals and chatting from the agent PWA, and the M1 tranche unlock. Phase 2.1 builds the data and rules they call, and the customer side that shows them.
- Masked calling: noted as a future option (§3.10).
- Reading photos sent on WhatsApp: the parser will support images, but wiring WhatsApp image messages into it is a one-line follow-up (§6, Q8).

## 3. Design

### 3.1 Website vs app (routes and layouts)

```
web/app/
  (site)/                 website: server components, static, SiteHeader + SiteFooter
    layout.tsx
    page.tsx              /                 website-home (mobile) · landing.png layout (desktop)
    how-it-works/         /how-it-works
    become-an-agent/      /become-an-agent
    pricing/              /pricing          reads GET /v1/public/fees (cached, revalidated hourly)
    help/                 /help             FAQ + "Find my order"
    privacy/  terms/      moved/added here  (terms is a placeholder like privacy, see Q6)
    opengraph-image.tsx   generated OG image per page (next/og), wordmark + headline
  (app)/                  customer app: AppFrame only, never the site header or footer
    layout.tsx            AppFrame, QueryProvider, app manifest link
    order/page.tsx        /order            1 Your list (customer-home)
    order/scan/           /order/scan       1b camera (customer-scan)
    order/items/          /order/items      2 We read your list (customer-items)
    order/agent/          /order/agent      3 Your agent (customer-agent)
    order/location/       /order/location   4 Location + confirm sheet (customer-location, -confirm)
    order/find/           /order/find       Find my order (kept from Phase 2)
    o/[token]/            /o/{token}        tracking (customer-tracking) + Items sheet
    o/[token]/chat/       /o/{token}/chat   chat (customer-chat)
    q/[token]/            /q/{token}        WhatsApp quote link (kept, restyled into the app frame)
  (agent)/ (admin)/ track/  unchanged, except the admin "Order chats" and "Markets" pages
```

- The Phase 2 routes `/order/list`, `/order/choose` and `/order/review` are removed. `next.config` redirects them to `/order`. Links already sent on WhatsApp (`/q/…`, `/o/…`) keep working.
- `app/(home)` and `app/(customer)` are folded into `(site)` and `(app)`.
- Every "Open the app" and "Start an order" is a plain `<Link href="/order">`.

**Website rendering**
- Pages are server components with no client JS beyond the menu sheet and FAQ `<details>`, so they are light on 3G.
- The pricing data uses `"use cache"` with `cacheLife("hours")`. If the API is down at build or revalidation, the page shows "See the exact fees in the app before you pay" instead of numbers, so it never shows stale bands.
- `metadataBase` comes from `NEXT_PUBLIC_SITE_URL`, so OG URLs are absolute and the domain lives only in env.
- Desktop:
  - **Home** uses the `landing.png` wide layout: a two-column hero, a 4-up step grid, the price section, a fees band, a family band, the agents card, FAQ and the amber close. Its words come from `website-home`, because the copy in `landing.png` predates the app (WhatsApp-first, "NIN-verified", "Pay into your Runns account"). See Q4.
  - **Other pages** centre a 720 px column.

**Site components** (`components/site/`)
- `SiteHeader`: wordmark, "Open the app", `WhatsAppButton`, menu button.
- `SiteNav`: the horizontally scrolling pill nav seen under the header on mobile.
- `MenuSheet`: a bottom sheet holding the same links.
- `SiteFooter`.
- `Eyebrow`, `NumberedSteps`, `FeeTable`, `Faq`.

### 3.2 App shell (component structure)

`components/app/`:

| Component | What it does |
| --- | --- |
| `AppFrame` | Full-height (`100dvh`) column. Above 480 px it centres a 430 px column on `#E9E7E0` with a soft shadow. Applies `env(safe-area-inset-*)` padding. No site chrome. |
| `TopBar` | Back button (44 px), title, `StepDots` (steps 1–4), `WhatsAppButton` top right on every app screen. |
| `StepShell` | `TopBar` + scrolling body + `StickyCta` (bottom, safe-area aware, shows the running total when given). One per step page. |
| `BottomSheet` | A `role="dialog"` sheet with a drag handle, snap points (peek, half, full) and swipe-down to close (pointer events with velocity). Escape closes it, focus is trapped while it is modal, and it is inert behind when modal. Non-modal "persistent" mode is used for the location and tracking sheets, which sit over the map. |
| `Skeleton` | Shimmer blocks (static under reduced motion). |
| `haptics.ts` | `tap()` / `success()` / `warn()` wrap `navigator.vibrate` (10, [10,40,10], 30 ms) when supported and when reduced motion is off. They never throw. |
| `transitions.ts` | `go(router, href, dir)` wraps `document.startViewTransition` (named `step-forward` / `step-back` slide-fade). With no support it uses a 150 ms CSS fade. Under `prefers-reduced-motion` it navigates instantly. |
| `useDraft()` | The draft order in localStorage (`runns.draft.v2`), read and written inside try/catch, with sessionStorage then memory as fallbacks, and versioned. Cleared after checkout succeeds. Back never loses anything. |
| `useDeliveryPoint()` | Device location with consent (`navigator.geolocation`, only after the customer taps "Use my location" or has granted it before), reverse-named through `/v1/places/reverse`. It drives "Delivering to … · Change". |
| `SavedPlaces` | Home, Office and named places on the device. After the phone code they are synced to the customer record (§3.9). |

Other app-wide rules:
- **Optimistic UI:**
  - item edits, the vehicle choice and chat sends update at once, and roll back with a toast on error;
  - every server write carries an idempotency key, so retries are safe.
- **Installable:**
  - `app/(app)/manifest.webmanifest` sets `start_url: /order`, `scope: /`, `display: standalone`, the brand icons and `theme_color #075E54`;
  - the existing `sw.js` is extended to cache only static assets and the app shell. It never caches API responses, order pages or tokens.
  - The agent PWA keeps its own scope.
- **Accessibility:**
  - every target is at least 44 px;
  - inputs have real `<label>`s;
  - focus is visible (`focus-visible` ring);
  - the sheets announce themselves;
  - axe runs on every app and website page in Playwright.

**WhatsApp button**
- The `WhatsAppButton` already exists: official logo, `aria-label="WhatsApp"`, `NEXT_PUBLIC_WHATSAPP_CHAT_URL`, and in `assistant` mode a ring outside the logo.
- It now sits top right on every app screen and in the site header.
- The official logo file still has to be placed by the founder (Phase 2 handoff). Until then the button shows the placeholder and the README explains why.

### 3.3 Map wrapper and provider choice

**Wrapper** (`components/map/`, all client-only and lazy-loaded with `next/dynamic` so the map never blocks first paint):

- `MapView`: one MapLibre GL instance with the style from `NEXT_PUBLIC_MAP_STYLE_URL`, attribution, and a vendored worker (Phase 2).
  - If WebGL or the tiles fail, it shows a static fallback card with the address text, so the flow still works.
- `CentrePinPicker` (customer-location):
  - a fixed centre pin, so the customer drags the map, not the pin;
  - `moveend` updates the point, debounced 400 ms, then the zone check and fee preview run;
  - "Drag the map to place the pin" shows on first use;
  - a locate-me button.
- `AreaMiniMap` (customer-agent): the shopping-area circle (radius setting), agent dots, the customer pin, and the label "Akpan Andem → you · 1.9 km".
- `TrackingMap` (customer-tracking):
  - the delivery pin and the numbered purchase stops in order, joined by a dotted line;
  - a pulse on the area while "Finding your agent";
  - the live agent marker behind `features.order_live_gps`.

**Provider comparison** (checked 2026-12-02):

| Need | Option | Cost | Limits | Uyo coverage | Verdict |
| --- | --- | --- | --- | --- | --- |
| Map tiles | **OpenFreeMap** (in use since Phase 2) | Free, no key | No published quota; a public, donation-funded service | OpenStreetMap: 6,562 road segments in the Uyo box, so the street geometry is good | **Keep** |
| Map tiles | MapTiler Cloud free | Free, but its terms limit the free plan to non-commercial use and R&D; commercial use needs a paid plan (Flex from about $25/month) | About 5,000 map sessions and 100,000 requests a month (third-party figures); the map is suspended when the quota runs out | Same OpenStreetMap base | No (licence) |
| Map tiles | Self-hosted Protomaps PMTiles of the Uyo area on R2 | About $0 (a small extract, R2 has free egress) | None | OpenStreetMap | Fallback if OpenFreeMap degrades; noted, not built |
| Search and reverse geocoding | Public Nominatim | Free | 1 request/s, no autocomplete allowed | OpenStreetMap: only **209 of 6,562** road segments in Uyo have a name, and there are 3 named places | No (policy and coverage) |
| Search | LocationIQ free | Free with a "Search by LocationIQ.com" link; limited commercial use | 5,000 requests/day, 2/s; autocomplete probably not on the free plan | Same thin OpenStreetMap names | Optional fallback behind a key, off by default |
| Search | MapTiler geocoding | Covered by the same free plan, so non-commercial only | About 1,000 search sessions a month | OpenStreetMap-based | No |
| Search | Google Places Autocomplete | Paid per request beyond a monthly free cap | Per request | Best in Uyo | **No per-order use** (phase rule) |
| Search and reverse | **Our own `places` index** in Postgres (pg_trgm): imported once from OpenStreetMap, plus market names, plus landmarks that admins add | $0 per request; a few MB of data | None | Starts thin, grows as admins add landmarks | **Recommended** |

**Recommendation**
- OpenFreeMap tiles, plus our own `places` search and reverse lookup.
- **Dragging the pin is the main way to set a location.** Search only moves the map. The customer's landmark text ("Blue gate, opposite the pharmacy") is what the agent reads.
- With so few street names in OpenStreetMap for Uyo, no free geocoder will beat a pin plus a landmark.
- LocationIQ is wired in as an optional `GeocodingProvider` (`GEOCODER_PROVIDER=off|locationiq`, `LOCATIONIQ_API_KEY`), used only when our index has no hit. It is off by default.

### 3.4 Markets registry and the Uyo import

**What OpenStreetMap has today** (checked 2026-12-02): one `amenity=marketplace` in the Uyo box, unnamed, at 5.0157, 7.9245. Itam and Akpan Andem are not in OpenStreetMap.

So:
- The OpenStreetMap import alone cannot seed the registry.
- The two markets seeded in Phase 2 stay, as `source=seed`, already verified.
- `make import-markets` adds OpenStreetMap candidates as **pending**.
- `make import-markets GOOGLE=1` adds Google Places candidates as **pending** (key required). See Q2 for Google's terms: we store the `place_id` only. The admin places the point themselves when verifying, so we never keep Google's coordinates.
- Admins can also add a market by hand on the map.

Admin **Markets** page (minimal): pending / active / rejected tabs, a map, and **Verify** (sets the point and radius, then active) or **Reject**. Only active markets are used anywhere.

"Popular near you this week" chips:
- the 5 items with the most recent observations at active markets within `popular.radius_m` (default 3 km) of the delivery point;
- otherwise Uyo-wide;
- tapping a chip appends a line to the list ("Pepper ").

### 3.5 Your list (customer-home, -scan, -items)

- **/order**:
  - headline "Your market *runs*, done for you" (styled with `<Slang>`; Q9);
  - the "Delivering to … · Change" card;
  - a lined `<textarea>`;
  - three buttons: **Scan list**, **Attach file**, **Voice note**;
  - the popular chips;
  - a sticky **Read my list**;
  - the caption "No sign-up. You only add your number at checkout".
- **Scan list** (/order/scan):
  - `getUserMedia({ video: { facingMode: "environment" } })`, with a capture button, a gallery picker and "Type instead" (T);
  - torch toggle where `MediaStreamTrack.getCapabilities().torch` exists;
  - fallback when there is no camera or permission: `<input type=file accept="image/*" capture="environment">`.
- **Attach file**: `accept="image/jpeg,image/png,image/webp,image/heic,image/heif,application/pdf"`, up to 10 MB (the client checks the size, the server checks the content).
- **Voice note**: the Phase 2 recorder (Ogg/Opus, English only, at most 120 s, `SpeechProvider`).
- **Image pipeline**: browser → `POST /v1/parse/image` (multipart) → stored, then a job token → poll (as for voice). In the worker:
  1. **Sniff** by content: JPEG, PNG, WebP, HEIC/HEIF or PDF. Anything else gets 415.
  2. **Normalise**:
     - HEIC → JPEG (`pillow-heif`);
     - PDF → the first `parse.pdf_max_pages` (3) pages rendered at 150 dpi (`pypdfium2`);
     - EXIF is applied for rotation and then **stripped** (phones put GPS in it);
     - images over 40 megapixels are refused before decoding (memory guard for the 512 MB host).
  3. **Downscale** to `parse.image_max_edge_px` (default **1,568 px** long edge, the largest size Claude reads without resizing it server-side; "about 1,600" in the prompt), JPEG quality 82.
  4. **Store** the normalised JPEG(s) as `MediaKind.list_photo` (authenticated, `private/lists`, signed URLs of at most 5 min). PDF and HEIC originals are **not** kept, only the JPEG pages, which keeps CLAUDE.md rule 10's image-type list intact. The `public_id` goes on the parse job.
  5. **Read**: `ParserProvider.read_image(images) -> ReadResult(lines, confidence)`.
     - The request sends only the image(s) and a fixed instruction: "transcribe shopping-list lines, ignore anything that isn't a shopping item (names, phone numbers, addresses, signatures)". No customer data goes with it.
     - Returned lines that look like a phone number or a bank number are dropped by the same masker the chat uses (§3.11) before anything is stored.
  6. **Match**: the lines go through the existing rules-first matcher, with the LLM fallback only for lines the rules can't match (Phase 2 behaviour).
  7. **Low confidence**: if confidence < `parse.image_min_confidence` (0.6) or fewer than 1 item is found, the customer sees "We couldn't read this clearly" with **Retake** / **Type it instead**.
- **/order/items** ("We read your list"):
  - a success banner, e.g. "We read 6 items from your photo. Prices are from markets near you.";
  - one card per item with a **Spend up to / Quantity** segmented toggle, its value and the estimate;
  - unpriced items get an amber border, "Not in our price list yet. Set the most you want to spend." and a required max-spend field;
  - **Add an item**;
  - swipe left reveals Delete, and each card also has a visible delete button (×) with `aria-label="Delete Garri"`;
  - a bottom sheet (peek) with "Shopping budget · N items ≈ ₦…", "Minimum ₦5,000" and **Choose your agent**, disabled below the minimum, with the reason shown.

### 3.6 Your agent (customer-agent)

- **Vehicle tiles** (Walker + bike, Bicycle, Motorbike):
  - each shows "from ₦X": shopping + delivery + service fee for the current shopping area to the delivery point if known, else to the nearest band;
  - vehicles the rules forbid (`market.vehicle_rules`: weight or distance) are hidden.
- **Find agents around** chips:
  - **Near me** (default: the nearest active market to the customer);
  - each active market within `agents.area_chip_radius_m` (default 5 km);
  - **Search** (a places search sheet, any place).
- **Mini map**: the area circle (`agents.area_radius_m`, default 1,000 m), the agents' dots, and the distance from the area to the customer.
- Header: "N agents around [place] · ~X min to you".
- **Agents** come from `AgentDirectory.around(area, vehicle)`:
  - Phase 2.1 keeps the stub, which returns `[SAMPLE]` agents placed inside the area (marked Sample);
  - Phase 4 swaps in live locations;
  - each card shows initials or photo, rating, number of orders ("212 orders"), distance from the area centre and one badge. **No phone numbers in the API or the UI.**
  - **Best match (recommended)** always comes first.
  - With none in the area: "No agents around [place] right now", with "nearest is 2.4 km away" and a **Near me** button.
  - The phrase "A pick that declines or times out falls back to best match" is stored on the order (`agent_preference.fallback = best_match`), and Phase 4 enforces it (90 s, setting `agents.pick_timeout_seconds`).
- Sticky summary: "Best match · Bicycle · around Akpan Andem", "Shopping near the place you chose keeps the fee and time down.", then **Set delivery location**.

### 3.7 Location and confirm (customer-location, -confirm)

- **Location**:
  - the `CentrePinPicker`, a search bar (our `places`), locate-me, the persistent sheet with the place name, "Shopping around Akpan Andem, 1.9 km away · Bicycle · ₦2,290 confirmed", the saved-place chips (Home, Office, + Save place), the landmark, the delivery time chips and **Review and pay**.
  - **Zone check** as in Phase 2: outside → "We don't deliver there yet", with the lead capture.
  - **Vehicle change**: if the pin rules out the chosen vehicle, a sheet says "Bicycles go up to 4 km. Motorbike: ₦2,690 instead" and offers **Use motorbike** or **Move the pin**.
  - **Delivery time chips**: the same-day chip comes first only when the float gate passes (§3.8); otherwise only the next-day slots show.
- **Confirm** (a modal `BottomSheet` over the dimmed map, at `?confirm=1` so Back closes it):
  - summary tiles (List, Agent, Deliver to);
  - "Shopping ₦… + fees ₦…" and the total, which expands into the Phase 2 `CostCard` breakdown;
  - the held-safe note (wording in Q5);
  - phone `+234` and a 6-box code: one hidden `<input autocomplete="one-time-code" inputmode="numeric">` drives the 6 visual boxes, and paste fills all six;
  - "Resend in 0:42 · By paying you agree to the privacy notice";
  - **Pay ₦…**.
  - Pay runs the Phase 2 checkout (OTP verify → `awaiting_payment` → payment stub), clears the draft and opens `/o/{token}`. The `quote_refreshed` 409 shows the new total in the sheet, as in Phase 2.

### 3.8 Quote rules

- **Shopping area**: `{kind: near_me|market|place, label, point, radius_m, market_id?}`.
  - Near me resolves to the nearest active market to the delivery point, or to the device point while there is no pin yet.
- **Delivery fee**: road distance (straight line × `geo.road_factor_bp`) from the **area centre** to the delivery pin, priced by vehicle band. It is locked in the quote and **never changes without an approval**, however many stops the agent makes.
- **Shopping estimate**, per item:
  - the median at the area's market if it has at least `quote.min_market_observations` (default 3) observations within `pricing.index_window_days`;
  - otherwise the Uyo-wide median;
  - plus the Phase 2 buffer.
  - The quote stores which basis each item used.
- **ETA** = travel time from the area to the delivery pin (distance ÷ `eta.speed_kmh.{vehicle}`, default walker 12, bicycle 14, motorbike 25) + `eta.shopping_minutes_base` (20) + `eta.per_stop_minutes` (8) × (expected stops − 1, where expected stops = 1 for a market area).
  - It is shown as "~X min to you" (rounded to 5).
- **Same-day**:
  - `FloatGate.allows_same_day(order_total_kobo) -> bool`, where open commitments + this order ≤ available balance − `float.safety_margin_kobo` (CLAUDE.md rule 19);
  - `orders.same_day_enabled` stays the master switch;
  - the Phase 2.1 implementation is `ClosedFloatGate`, which always returns False (no balance API until Phase 3);
  - the gate logic itself is unit-tested with a fake balance.

### 3.9 Agents shop wherever the price is right (data and rules now, agent screens in Phase 4)

- **Purchases**: each records photo (`receipt`/`item_image` media), price, quantity, GPS point and accuracy, the time, `market_id` if the point is inside an active market's radius (else `place_kind=shop`), and its approval if one was needed.
- **Approvals** (`order_approvals`):
  - kinds: `leave_area` ("Crayfish isn't here, go to Itam? +₦200 delivery"), `price_over`, `quantity_change`, `substitute`;
  - each has a delta in kobo, an expiry (`approvals.ttl_minutes`, default 10) and a status of pending, approved, declined or expired;
  - the customer decides on the tracking banner, in the Items sheet or on the chat card, and it is logged as an order event;
  - the domain rules (`orders/purchases.py`, pure and fully unit-tested):
    - a purchase outside the area with no approved `leave_area` → rejected or flagged;
    - a price or quantity off the quote beyond tolerance → needs `price_over`/`quantity_change` first;
    - the delivery fee changes only through an approved `leave_area`.
- **Fraud flags** (`order_flags`, shown to admins):
  - `outside_area_unapproved`;
  - `outside_service_area` (point not in an active zone);
  - `impossible_speed` (two consecutive purchases needing more than `fraud.max_speed_kmh`, default 40);
  - each flag stores its evidence; an admin clears it or confirms it.
- **M1** (documented for Phase 3/4, not built): the first tranche unlocks on a selfie plus agent GPS inside the shopping area (circle), capped by tier, with no single-market geofence. Later tranches unlock only from approved purchases. `docs/handoff` will propose the system-design wording.

### 3.10 Tracking (customer-tracking)

- `GET /v1/orders/by-token/{t}/tracking` gives one payload:
  - status pill text, 4-step progress (Paid, Shopping, On the way, Delivered), area, delivery pin, stops, agent card (no phone), ETA, "N of M items bought", money held and released (from the order total now, from the ledger in Phase 3), pending approvals, unread chat count, and `features`.
- States shown now:
  - `awaiting_payment`: "Payment not live yet", with a disabled Pay and an explanation;
  - `funded` with no agent: "Finding your agent", with a pulse on the area;
  - `cancelled` and `expired`.
  - Phase 4 states render from the same payload once data exists.
- Polling: TanStack Query `refetchInterval: tracking.poll_seconds` (10), paused while the tab is hidden.
- **Call agent**:
  - the button is an `<a href="/api/v1/orders/by-token/{t}/call">`;
  - the server checks the window (status in `agent_assigned`, `shopping`, `extra_approval`, `out_for_delivery`, `arrived`, with an agent assigned), logs an `order_events` `call_started`, and answers `302 Location: tel:+234…`;
  - outside the window it answers 409 problem+json and the button is disabled with "Calling opens when your agent starts shopping";
  - the number never appears in our HTML or JSON. The phone's dialer will still show it, and masked calling (a virtual number) is a future option (Q3).
- **Items sheet**: every item with its status (waiting, bought with photo and price, needs your OK, skipped).

### 3.11 Chat (customer-chat)

- `order_messages`: order_id, sender_role (customer|agent|ops), sender_id, body, media_public_id, client_id (idempotency), masked (bool), created_at, read_at.
- `GET /messages?after=<id>` (polled every 10 s), `POST /messages` (text or photo), `POST /messages/read`.
- **Masking** (`app/chat/masking.py`, both directions, on write):
  - Nigerian phone numbers (with spaces, dashes or +234), 10-digit bank account numbers, and payment requests ("send money to", "transfer to my account", "pay me directly", bank names next to digits);
  - they are replaced with "•••" plus a note: "For your safety we hid a number. Pay only through Runns.";
  - the original is kept in `order_messages_raw` (admin-only, dispute evidence) and never served to the other party.
- Quick replies: "Any substitute is fine", "Ask me first", "Thank you".
- Photos are `MediaKind.chat_photo` (authenticated, signed).
- Approval cards are rendered inline from approval events.
- **Until Phase 4**, customer messages go to Runns ops:
  - admin **Order chats** inbox under admin auth: orders with unread customer messages first, then the thread, then a reply box (sender_role=ops);
  - the header says "Runns support" instead of the agent's name.
- Chat and tracking add **zero** WhatsApp messages.

### 3.12 WhatsApp flow changes

- **Welcome**: the market list message is removed. The new text is "Welcome to Runns 👋 Send your market list (type it or send a voice note in English) and your location pin. We'll shop it at the markets near you." It is still 1 message.
- **Area by text** (optional): "around Itam", "from Akpan Andem" or "near Ewet market" in the list text sets `shopping_area` when the name matches an active market or a place. Otherwise it is Near me from the pin.
- The quote message says "Shopping around Akpan Andem (1.9 km)" instead of "Your list at …".
- The budget is unchanged: **6 customer messages per order**. No new message types.
- Template wording is fixed per the runs rule (e.g. "I can help with market shopping and your Runns orders…").

### 3.13 Wording rule ("runs" only in headlines)

- **Allow-list** (`web/copy-allowlist.json`, shared with the backend test): "Your market runs, done for you", "Send market runs to family in Uyo" and any headline the founder adds.
- **`check:copy`** parses `.ts`/`.tsx` with the TypeScript compiler API and inspects only user-visible strings: string literals, template literals and JSX text. It fails on `\bruns?\b` (case-insensitive) unless the whole string is allow-listed. Code identifiers (`run_type`, `runType`) and comments are not flagged. "Runns" never matches.
- **Backend**: `tests/test_copy_escrow.py` becomes `test_copy.py`. It applies the same rule to the string constants (via `ast`) of user-facing modules: `conversation/templates.py`, `runtypes/*/copy.py`, `channels/whatsapp/*` templates, SMS texts and problem `title`/`detail` strings.
- **Sweep** of the website, app, agent PWA, admin and WhatsApp templates: "Market run" → "Market shopping", "My runs" → "My orders", "212 runs" → "212 orders", "Same-day runs" → "Same-day delivery is coming soon", and so on. Internal names (`run_type`, `RunType`) stay.
- **BRAND.md**: add a section "Wording: runs" with the rule above (Q10).

### Data model changes (one migration, `20261203_0007_customer_app.py`, with downgrade)

| Table | Change |
| --- | --- |
| `markets` | Add `point geometry(Point,4326)` (GiST), `radius_m int not null default 150`, `source` (`seed\|osm\|google\|admin`), `external_ref` (OpenStreetMap id or Google `place_id`, unique per source), `status` (`pending\|active\|rejected`), `verified_by`, `verified_at`. Backfill the 2 seeded markets: point = geofence centroid, `source=seed`, `status=active`. `geofence` becomes nullable (kept for history). `is_active` is replaced by `status` (a view-compatible property in the model). |
| `places` (new) | `id`, `name`, `kind` (`road\|area\|landmark\|market`), `point`, `source`, `external_ref`, `search` (trigram index on the lowercased name), `is_active`. For search and reverse lookup. |
| `orders` | Add `area_kind`, `area_label`, `area_point geometry(Point)`, `area_radius_m`, `area_market_id` (FK markets). `market_choice` is deprecated (kept, no longer written). `market_id` stays the pricing-basis market. |
| `order_quotes` | Add `eta_minutes`, `price_basis` (JSONB per item: `market` or `uyo`). |
| `order_purchases` (new) | `order_id`, `order_item_id`, `price_kobo bigint`, `quantity_milli`, `photo_public_id`, `point`, `accuracy_m`, `market_id` (nullable), `place_kind` (`market\|shop`), `approval_id` (nullable), `recorded_at`, `recorded_by`. |
| `order_approvals` (new) | `order_id`, `kind`, `order_item_id` (nullable), `delta_kobo bigint`, `payload` JSONB, `status`, `expires_at`, `decided_at`, `decided_by`. |
| `order_flags` (new) | `order_id`, `kind`, `evidence` JSONB, `status` (`open\|cleared\|confirmed`), `reviewed_by`, `reviewed_at`, `created_at`. |
| `order_messages` (new) | as in §3.11, with index `(order_id, id)`; `order_messages_raw` (`message_id` PK/FK, `original_body`) for masked originals. |
| `customer_places` (new) | `customer_id`, `label` (`home\|office\|<custom, 40 chars>`), `point`, `landmark`, `updated_at`; unique `(customer_id, label)`; at most `customers.max_saved_places` (10). |
| `parse_jobs` | Add `media_public_ids text[]` and `source_kind` (`text\|voice\|image\|pdf`). |
| `ai_usage` | Add the `kind` value `vision`; cost is in kobo as before. |
| `media` / `MediaKind` | Add `list_photo` and `chat_photo` (authenticated, image, `private/lists`, `private/chat`). |
| `order_events` | New event names: `call_started`, `approval_decided`, `message_flagged`, `area_set`. No schema change. |

**Saved places sync** (no new customer login):
- Places live on the device.
- The checkout request carries them, and the server upserts them on the customer after the OTP is verified.
- The checkout response returns the customer's saved places, which the device merges.
- So a second device gets them after its first checkout.

**Pruning**: `order_messages_raw` and chat photos are kept as dispute evidence for `chat.retention_days` (180), then pruned by the daily maintenance task. Purchase GPS follows the 30-day location-history rule, except points attached to an open flag or dispute.

### API

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/v1/public/fees` | public | Shopping and delivery bands per vehicle, a worked example (computed by `pricing.service_fee`), `prelaunch_notice` (bool, setting `site.fees_may_change`) |
| GET | `/v1/public/popular?lat&lng` | public | "Popular near you this week" items |
| GET | `/v1/areas?lat&lng` | public | Active markets near the point (chips), the nearest one, distances |
| GET | `/v1/places/search?q&lat&lng` | public, rate-limited | Our `places` index (+ LocationIQ when enabled and empty) |
| GET | `/v1/places/reverse?lat&lng` | public, rate-limited | The nearest named place, for "Delivering to …" |
| POST | `/v1/parse/image` | public, rate-limited | Multipart image or PDF (≤ 10 MB) → `{token}`; poll `GET /v1/parse/jobs/{token}` (existing) |
| PATCH | `/v1/orders/current` | draft cookie | Adds `shopping_area` (`near_me`, `{market: slug}`, `{place: {label, lat, lng}}`) |
| GET | `/v1/orders/current/vehicles` | draft cookie | Allowed vehicles with "from" fees and ETA for the current area |
| GET | `/v1/orders/current/agents?area=…` | draft cookie | `{count, eta_minutes, area, nearest_distance_m?, agents[]}` (no phones) |
| POST | `/v1/orders/current/checkout` | draft cookie | + `saved_places` in and out |
| GET | `/v1/orders/by-token/{t}/tracking` | order token | Tracking payload (§3.10) |
| GET | `/v1/orders/by-token/{t}/call` | order token | Logs `call_started`, then 302 `tel:`; 409 outside the window |
| GET/POST | `/v1/orders/by-token/{t}/messages` | order token | Chat list / send (text, or photo via multipart) |
| POST | `/v1/orders/by-token/{t}/messages/read` | order token | Mark as read |
| POST | `/v1/orders/by-token/{t}/approvals/{id}` | order token | `{decision: approve\|decline}` → `transition`-safe decision + event |
| GET | `/v1/admin/order-chats` · `/v1/admin/order-chats/{order_id}` | admin | Inbox and thread |
| POST | `/v1/admin/order-chats/{order_id}/messages` | admin | Ops reply |
| GET/POST | `/v1/admin/markets` · `/v1/admin/markets/{id}/verify` · `/reject` | admin (owner, ops) | Market registry review |
| GET/POST | `/v1/admin/order-flags` · `/{id}/review` | admin | Fraud flag list and decision (minimal) |

`openapi.json` and the web types are regenerated.

### State machine / flows

- **No new order statuses.** Approvals, purchases, messages and calls are side records with `order_events`.
- An approval decision runs under the order row lock (`SELECT … FOR UPDATE`, the same helper as `transition`), so a decision can't race a status change.
- `orders.state_machine.transition` stays the only writer of `order.status`.

### WhatsApp messages

| Message | Category | Billed to | Count per order |
| --- | --- | --- | --- |
| Welcome (now text, no market list) | service | Runns | 1 (unchanged) |
| Quote (says "Shopping around X") | service | Runns | 1 (unchanged) |
| Others (unchanged from Phase 2) | — | — | — |

Customer messages per order after this phase: **6** (budget 6). Tracking and chat use the web only.

### Money and ledger impact

- No journals are posted (payment is still a stub).
- "Money held / released" on tracking shows the order total and ₦0 until Phase 3 reads the ledger.
- Fees: the delivery fee basis changes from "the market" to "the area centre". The unit-economics test (rule 17) is re-run over Near me, chosen-market and place areas; every order type must still land at ₦200 ± ₦10.
- Approval deltas are stored in kobo for Phase 3 to journal.

### Screens

The wireframes used are listed at the top of this spec. Gaps and choices (also in the handoff):
- The confirm sheet sits at `?confirm=1` on `/order/location` so it stays over the map.
- No wireframe exists for the empty agent area, the vehicle-change sheet, "We couldn't read this clearly", the Items sheet, the ops "Runns support" chat header, admin Order chats or admin Markets. They are built in the same style.
- `/terms` has no wireframe: it is a placeholder (Q6).

### Configuration

New `settings` (all seeded, all editable):
- `markets.default_radius_m` 150
- `agents.area_radius_m` 1000
- `agents.area_chip_radius_m` 5000
- `agents.pick_timeout_seconds` 90
- `popular.radius_m` 3000
- `popular.count` 5
- `quote.min_market_observations` 3
- `eta.speed_kmh` `{walker: 12, bicycle: 14, motorbike: 25}`
- `eta.shopping_minutes_base` 20
- `eta.per_stop_minutes` 8
- `float.safety_margin_kobo` 2,000,000 (₦20,000; used from Phase 3)
- `approvals.ttl_minutes` 10
- `approvals.price_tolerance_bp` 0 (any difference asks)
- `fraud.max_speed_kmh` 40
- `parse.image_max_edge_px` 1568
- `parse.pdf_max_pages` 3
- `parse.image_min_confidence` 0.6
- `parse.max_upload_bytes` 10,485,760
- `tracking.poll_seconds` 10
- `chat.poll_seconds` 10
- `chat.retention_days` 180
- `customers.max_saved_places` 10
- `site.fees_may_change` true
- features:
  - `features.order_live_gps` false;
  - `features.order_real_agents` false;
  - `features.order_agent_approvals` false (agent-raised approvals, Phase 4);
  - `features.order_chat` → **true** (chat with ops now);
  - `features.order_live_purchases` false.

New env:
- web: `NEXT_PUBLIC_COMPANY_LEGAL_NAME`, `NEXT_PUBLIC_SITE_URL`;
- API, optional: `GOOGLE_PLACES_API_KEY` (import only), `GEOCODER_PROVIDER` (default `off`), `LOCATIONIQ_API_KEY`.
- All of them are documented in `.env.example`, `render.yaml` (`sync: false`) and `deploy/vercel/README.md`.

New dependencies:
- API: `pillow` (with `pillow-heif`) and `pypdfium2`; wheels exist, so there is no system package in the image;
- web: none beyond what is already installed (MapLibre, TanStack Query).

### Vision cost per list

- **Model**: `claude-haiku-5-5` (the current `PARSER_MODEL`), at $0.10 per million input tokens and $0.50 per million output tokens for prompts under 100k tokens.
- **Image size**: an image of at most 1,568 × 1,176 px is about 2,500 tokens (about one token per 28 × 28 patch). The newer tokenizer adds about 30% on text.

| Input | Input tokens | Output tokens | Cost (USD) | Cost at ₦1,600/$ |
| --- | --- | --- | --- | --- |
| One photo + instruction | ≈ 4,500 | ≈ 600 | ≈ $0.00075 | **≈ ₦1.2** |
| PDF, 3 pages | ≈ 9,500 | ≈ 900 | ≈ $0.0014 | **≈ ₦2.3** |
| Photo + LLM fallback for unmatched lines | + Phase 2 parse | | | **≈ ₦2–4** |

- All of these are well inside the ₦30 per order AI budget (`pricing.ai_cost_kobo`), so the service-fee formula doesn't change.
- Every read logs tokens and cost in kobo to `ai_usage` (`kind=vision`).
- The handoff reports the average and p95 from the golden photo set and from real reads in the sandbox.

## 4. Acceptance criteria

- [ ] The website pages render server-side with metadata and OG images, share one header and footer (legal name from env), link every CTA to `/order`, and are mobile-first. Desktop home uses the landing layout; other pages use a 720 px column.
- [ ] The pricing page bands equal the seeded `fee_rules` (asserted in a test), with "Fees may change before launch" while `site.fees_may_change` is true.
- [ ] The app never shows the site header or footer. Above 480 px it is a 430 px column on `#E9E7E0`. It has safe areas, 44 px targets, visible focus, no motion under reduced motion, and is installable.
- [ ] Flow `/order` → scan/attach/voice → items → agent → location → confirm → `/o/{token}` works at 390×844. Back keeps everything. The draft survives a reload until checkout.
- [ ] No market picking anywhere (web or WhatsApp). The delivery point comes first. Areas are Near me, active market chips or Search.
- [ ] `make import-markets` adds OpenStreetMap (and optionally Google) candidates as pending. An admin verify makes one active. No per-order paid map calls.
- [ ] Photo, HEIC and PDF lists are read through vision, downscaled to ≤ 1,568 px, EXIF stripped, stored as `list_photo`, matched rules-first, with a low-confidence fallback. Cost is logged per read.
- [ ] Item cards: toggle, estimate, unpriced max-spend, add, swipe delete plus a visible delete, and a budget sheet with the ₦5,000 minimum.
- [ ] Agent step: forbidden vehicles hidden, "from" fees per area, Near me default, chips and search, mini map, "N agents around X · ~Y min", the empty-area state, Best match first, no phone numbers.
- [ ] Location: centre-pin map, search, locate-me, saved places (device, then customer after OTP), landmark, slots (same-day only when the gate passes), the zone check and the vehicle-change sheet.
- [ ] Confirm sheet: tiles, an expandable breakdown, held-safe note, phone, 6-box OTP (autocomplete and paste), Pay (stub), then `/o/{token}`.
- [ ] Quote: delivery from the area centre, locked; market medians when there are ≥ 3 observations, else Uyo-wide plus buffer; ETA formula; the same-day float gate (closed stub). The unit-economics test still passes.
- [ ] Purchases, approvals and fraud rules are implemented and tested: leaving the area needs approval, price/quantity differences need approval, and the three flags.
- [ ] Tracking: map, states (Finding your agent, Payment not live yet), status pill, approval banner, sheet with progress, Chat (unread), Call agent (logged, window-gated, number never in HTML/JSON), Items x/y, money held/released, PIN note, 10 s polling.
- [ ] Chat: send and receive with ops via the admin inbox, quick replies, photos, approval cards, masking in both directions, originals kept for disputes.
- [ ] Wording: the BRAND.md rule exists, `check:copy` and the backend copy test flag "run"/"runs" outside the allow-list, and the whole sweep is done.
- [ ] Customer WhatsApp messages per order stay at 6. A test asserts it.
- [ ] Lint, types and tests are green. The migration has a downgrade. OpenAPI and the web types are regenerated. CHANGELOG is updated. The handoff is written. The PR into `dev` has CI green.

## 5. Test plan

**Backend unit**
- image normalisation: HEIC→JPEG, PDF first 3 pages, EXIF stripped, ≤ 1,568 px, the 40 MP and 10 MB limits, 415 on other types;
- vision provider with an injected fake transport: confidence and cost logging;
- chat masking: phones in every common format, 10-digit accounts, payment phrases, and no false positives on prices like "₦2,900" or "2 mudu";
- the call-window rule;
- quote basis by area: Near me vs a chosen market, with the fee lower when closer; market medians vs the Uyo-wide fallback at 2 and 3 observations;
- ETA;
- leaving the area needs approval;
- price/quantity approvals;
- fraud flags: outside area, outside service area, speed > 40 km/h;
- the same-day float gate with a fake balance, plus the master switch;
- WhatsApp: no market question, area by text, the budget still at 6;
- the copy rule.

**Backend integration** (real Postgres)
- migration up/down;
- `import-markets` with a recorded Overpass fixture, then pending, then verify, then active;
- places search and reverse;
- `/v1/public/fees` equals the seed;
- tracking payload per status;
- messages API, including idempotent `client_id`;
- approval decision under the row lock;
- admin chats and markets.

**Web unit** (vitest)
- `useDraft` (corrupt storage, quota errors);
- `BottomSheet` swipe threshold maths;
- OTP box paste and split;
- `transitions` fallback;
- copy-allowlist parser.

**Playwright 390×844** (mock API, screenshots attached to the report)
- scan via a fixture image (fake camera stream with `--use-fake-device-for-media-stream`) and attach a PDF;
- Near me vs a chosen area (fee lower when closer), and the empty-area fallback;
- vehicle switch on a far pin;
- confirm sheet with a pasted code;
- tracking states;
- chat send and receive;
- axe on each screen;
- reduced-motion run.

**Website Playwright**
- every page renders, and its CTAs go to `/order`;
- the pricing page matches the seeded bands (fixture taken from `seed_data` via the generated JSON);
- desktop layout at 1440.

**Manual (sandbox)**
- real phone camera scan on Android Chrome and iOS Safari;
- install to home screen;
- Call agent hand-off to the dialer (both OSes);
- 3G throttled Lighthouse on `/` (target LCP < 2.5 s);
- the vision cost average and p95 on 20 real list photos.

## 6. Risks and open questions

For each question, the default is what I'll do if nobody answers.

1. **OpenStreetMap barely knows Uyo's markets** (1 unnamed marketplace, and no Itam or Akpan Andem). Default: keep the two seeded markets active; the import adds pending candidates; admins add the rest on the map. *Founder: list the markets you want live at launch.*
2. **Google Places terms**: coordinates may be cached for 30 days only, while `place_id` may be kept. Default: the Google import stores `place_id` and name as a **pending** candidate, and the admin places the point themselves when verifying, so we never keep Google coordinates. The importer is off unless `GOOGLE_PLACES_API_KEY` is set.
3. **Call agent shows the agent's number in the dialer.** The rule is that our UI never renders it; the dialer still does. Default: accept this until masked calling (a virtual number provider, Phase 5+). Calls are logged.
4. **`landing.png` copy is out of date** (WhatsApp-first, "NIN-verified", "Pay into your Runns account", "Send a market run to family"). Default: use its wide layout, with the `website-home` copy. The family band becomes "Send market runs to family in Uyo", and its CTA is "Start an order" (card payment lands in Phase 3).
5. **The held-safe wording in the wireframes** ("The agent only gets it as you approve each item") is not quite true: under M1 the first tranche unlocks at market check-in, before any approval. Default: "Your money is held safe. The agent gets it in parts as they shop, each part backed by a photo and price you can see. Anything not spent comes back to you." This is the Phase 2 text and is accurate. Flagged for claude.ai.
6. **No `/terms` page or wireframe.** Default: a placeholder page like `/privacy`, with `[LEGAL]` markers and a link in the footer.
7. **Same-day never shows in 2.1**, because the float gate is closed until Phase 3 (and `orders.same_day_enabled` is false). The wireframe's "Today, by 6 pm" chip appears only once both are on.
8. **WhatsApp photo lists**: the image parser will exist, but wiring WhatsApp image messages to it isn't asked for. Default: not in 2.1; it is suggested for Phase 3 (no extra messages).
9. **"runs" styling**: the wireframes show the headline plain; the founder asked for slang styling (italic, slightly larger, a colour shade). Default: keep `<Slang>` wherever "runs" appears in a headline.
10. **BRAND.md belongs to claude.ai** (CLAUDE.md: wireframes are updated only by claude.ai), but this prompt asks me to add the rule. Default: add the "Wording: runs" section in this PR, as the prompt explicitly asks, and point it out in the handoff.
11. **Image work on the 512 MB host**: HEIC and PDF decoding can spike memory. Default: the 40 MP guard, one image job at a time (a procrastinate queue `parse_media`, concurrency 1), pages rendered one by one, and `/tmp` only.
12. **View Transitions** need iOS 18+ or Chrome 111+. Older phones get the fade. No risk to function.
13. **Chat before agents exist** means ops must watch the inbox. Default: the admin Overview shows an "Unread order chats" count. There is no push notification in 2.1.

## 7. Estimate

Large: about 10 working days, in this order (each one or more small PRs' worth of commits on the branch):

1. Migration and models (markets registry, places, area, purchases, approvals, flags, messages, saved places, media kinds), `make import-markets`, and admin Markets.
2. Quote rules (area basis, medians, ETA, float gate), the unit-economics re-run, and WhatsApp flow changes.
3. Image and PDF reading (normalise, store, vision, cost log), plus golden photos.
4. Public and app endpoints: fees, popular, areas, places, vehicles, agents by area, tracking, call, messages, approvals. Then OpenAPI and types.
5. Wording rule (BRAND.md, `check:copy` AST, backend copy test) and the sweep.
6. Website: layout, 5 pages plus privacy and terms, OG images, the pricing data.
7. App shell: AppFrame, TopBar, StepShell, BottomSheet, transitions, haptics, draft, manifest and SW.
8. App screens: list, scan, items, agent, location, confirm.
9. Tracking, Items sheet, chat, and the admin Order chats inbox.
10. Playwright 390×844 with screenshots, website tests, axe, docs (CHANGELOG, deploy READMEs, `.env.example`), the handoff, and the PR.
