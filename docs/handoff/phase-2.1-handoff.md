# Phase 2.1 handoff · Customer app redesign + website

For: claude.ai (via the founder)
Status: Complete (with sandbox checks still to do; see §4 and §6)
PR: https://github.com/Ofektom/runns/pull/26 into `dev` · CI: see the PR checks
Spec: `docs/specs/phase-2.1-customer-app.md` (approved 2026-12-03, review A–I applied)

## 1. What was built

**Website at `/`** (`app/(site)/`, `components/site/`)
- **Pages:** home, how it works, become an agent, pricing and safety, help, privacy, terms (placeholder). All are server-rendered and static.
- **Pricing:** reads `GET /v1/public/fees`, cached for an hour. If the API can't be reached it loads the fees in the browser, or says "See the exact fees in the app".
- **Layout:**
  - one header on every page (wordmark, "Open the app", WhatsApp icon, menu sheet, page pills on phones) and one footer;
  - the legal name comes from `NEXT_PUBLIC_COMPANY_LEGAL_NAME`;
  - one Open Graph image, with `metadataBase` from `NEXT_PUBLIC_SITE_URL`;
  - desktop home follows the `landing.png` layout (two-column hero, price section, fees band, family band, agents card, FAQ, amber close); other pages use a 720 px column.

**Customer app at `/order`** (`app/(app)/`, `components/app/`)
- **Shell:**
  - `AppFrame`: a 430 px column on `#E9E7E0` above 480 px, with no site chrome;
  - `TopBar` with step dots and the WhatsApp button, `StickyCta`, `BottomSheet` (drag handle, swipe down, focus trap, Escape);
  - skeletons, View Transitions with a fade fallback and nothing under reduced motion, vibration on key taps, safe-area insets;
  - installable through `public/app.webmanifest` and `public/sw-app.js` (static files and the `/order` shell only; never API responses or tokens).
- **Flow:**
  - list (type, scan, attach, voice) → items (cards, swipe or × to delete, add, note for the agent in text or voice up to 60 s, budget sheet with the ₦5,000 minimum);
  - → delivery spot (fixed centre pin, search, locate-me, saved places, landmark, delivery time; outside the zone you can leave your number);
  - → nearest agents (vehicle tiles with "from" fees, mini map, "N agents near you · ~X min", Best match plus swipeable cards, empty state with WhatsApp and Notify me, vehicle-change sheet);
  - → confirm sheet at `/order/agent?confirm=1` (summary tiles, breakdown on tap, held-safe note, phone, 6-box code with paste and one-time-code autofill, Pay);
  - → `/o/{token}` tracking (map, status pill, approval banner, 4-step progress, Chat with unread badge, Call agent, Items sheet, held/released, PIN note);
  - → `/o/{token}/chat` (bubbles, notices, approval cards, quick replies, photo and voice messages).
  - The draft lives in localStorage (`runns.draft.v2`), with sessionStorage and then memory as fallbacks.
- **Maps:**
  - MapLibre with OpenFreeMap, failing over automatically to the self-hosted Protomaps style (`NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL`), then to a no-map mode;
  - the tracking map draws only the delivery pin and the agent marker.

**Backend**
- **Migration 0007:** markets registry columns, `places`, the order's matched area, `order_purchases`, `order_approvals`, `order_flags`, `order_messages` and the masked originals, `customer_places`, `leads.reason`, `parse_jobs.media_ids`, and chat switched on.
- **Markets:** `make import-markets` and `make import-places` (OpenStreetMap, read once). Agent-dwell candidates, an optional Google lookup that keeps the place ID only, and admin verify or reject.
- **Matching (`app/dispatch/matching.py`):** score = agent → their nearest market + market → pin. Hard caps per vehicle: walker 3 km, bicycle 6 km, motorbike 12 km. The pick sets the internal area and re-quotes. Moving the pin more than 1 km matches again. WhatsApp keeps the quoted nearest market.
- **No markets for customers:** removed from `public/config`, `locations/resolve`, the order and quote responses, WhatsApp copy and the run-type copy. A contract test walks every customer response schema, and a response scan checks the whole flow.
- **Prices:** a market's own medians once it has 3 or more recent prices, else the Uyo-wide median. Each item's basis is stored in the quote. The ETA is in the quote.
- **Reading list photos and PDFs:**
  - `/v1/parse/image` (`app/parsing/images.py`) takes JPEG, PNG, WebP, HEIC or PDF (first 3 pages), shrinks to 1,568 px, strips EXIF, refuses anything over 40 MP and decodes one file at a time;
  - pages are stored as private `list_photo`;
  - Claude vision reads them; lines that look like phone or bank numbers are dropped; rules-first matching follows; low confidence gets "We couldn't read this clearly";
  - each read is costed in `ai_usage` (purpose `vision`).
- **Purchases, approvals and fraud (`app/orders/purchases.py`):**
  - automatic approval up to the lower of 5% and ₦200, with a chat notice;
  - an unanswered approval expires (job `orders.expire_approvals`, every minute): the item is skipped and its money stays for the refund, and it can never be bought afterwards;
  - leaving the shopping area needs an approved request and raises a flag otherwise;
  - speed flags per vehicle (walker 15, bicycle 30, motorbike 70 km/h); GPS readings worse than 50 m are ignored.
- **Tracking and calls:** a typed tracking response. Call agent logs `call_started` and redirects to `tel:`; it answers 409 outside the active window.
- **Chat (`app/chat/`):** masking both ways, client IDs so retries don't duplicate, unread counts, photos and voice. The note for the agent becomes the first message at checkout. Admin "Order chats" inbox.
- **Saved places:** sent with checkout and returned.
- **New endpoints:** public fees and popular items, place search and reverse lookup, the nearby-agents count, and admin markets and fraud flags.
- **Map files:** `make map-tiles` builds them and `make map-upload` sends them to the public R2 map bucket (`S3_BUCKET_MAP`).

**Wording:** BRAND.md has a "Wording: runs" section. `web/copy-allowlist.json` is shared by the web `check:copy` (which parses the TypeScript, so only user-visible strings count) and the backend `tests/test_copy.py`. The copy is swept across the website, app, agent PWA, admin, WhatsApp templates and API messages.

**Tests**
- Backend: 543+ pytest, plus new files `test_markets_registry`, `test_matching`, `test_purchases`, `test_customer_app_api`, `test_list_images`, `test_chat_masking`, `test_public_fees_fixture`.
- Web: 66 vitest.
- Playwright: `e2e/app.spec.ts` at 390×844 attaches screenshots for every step; `e2e/site.spec.ts` covers the website. CI now keeps the Playwright report on every run.

## 2. Acceptance criteria

| Criterion | Result | Evidence |
| --- | --- | --- |
| Website pages: server-side rendering, header and footer, CTAs to `/order`, no market names | Met | `e2e/site.spec.ts` (each page, axe, screenshots); `pnpm build` shows them static |
| Pricing page equals the seeded bands | Met | `test_public_fees_match_the_seeded_bands`; `e2e/fixtures/fees.json` is produced from the seed and `test_public_fees_fixture` fails on drift; site.spec compares the page with it |
| App shell (430 px column, no site chrome, safe areas, 44 px targets, reduced motion, installable) | Met | app.spec "430 px column", "reduced motion"; axe on every screen; `app.webmanifest` |
| Flow at 390×844, Back keeps everything, the draft survives a reload | Met | app.spec "whole order", "PDF list … Back keeps everything" |
| No markets for customers, no area chips, no `/v1/areas` | Met | `test_no_customer_response_schema_has_a_market_field`, `_no_market` scans, app.spec body check |
| Matching: caps, Best match plus 5, "X km away", empty state, lock and re-quote, re-match beyond 1 km | Met | `test_matching.py`, `test_customer_app_api.py`, app.spec "far pin" |
| Vehicles: "from" fees, forbidden ones hidden, switch sheet | Met | app.spec "vehicle switch" |
| Markets registry: import, dwell, Google place ID only, admin verify | Met | `test_markets_registry.py` |
| Maps: OpenFreeMap, Protomaps failover, own search, agent and pin only on tracking | Met (fallback files not yet uploaded) | app.spec "map falls back" (CI builds with a test fallback URL) |
| Photo and file lists: vision, ≤ 1,568 px, EXIF stripped, `list_photo`, low confidence, cost logged | Met | `test_list_images.py` |
| Items step, note for the agent (text and voice ≤ 60 s) | Met | app.spec; `test_note_for_agent_*` |
| Location: saved places sync, zone check, nearby count | Met | `test_note_for_agent_opens_the_chat_and_places_are_saved`, app.spec |
| Confirm sheet with pasted code | Met | app.spec |
| Quote: delivery from the matched market, medians at 3 or more, ETA, same-day gate closed, rule 17 | Met | `test_matching.py`, `test_orders.py`, existing unit-economics tests pass |
| Approvals: automatic tolerance, expiry skips the item, never buy without approval | Met | `test_purchases.py` |
| Fraud flags | Met | `test_purchases.py` |
| Tracking states, Call agent logged and window-gated, number never in HTML or JSON | Met | `test_tracking_states_and_no_phone_anywhere`, `test_call_is_closed_*`, app.spec |
| Chat with ops, masking, photos, voice, approval cards | Met (voice recording isn't automated in a browser test) | `test_chat_with_ops_*`, app.spec (text, photo, inline approve) |
| Wording rule | Met | `pnpm check:copy`, `tests/test_copy.py`, `tests/check-copy.test.ts` |
| WhatsApp: no market, still 6 messages | Met | `tests/conversation/test_budget.py`, `tests/channels/test_whatsapp.py` |
| CLAUDE.md rules 20 and 21 amended | Met | CLAUDE.md |

**Vision cost per list.** No real reads have been made yet: `PARSER_PROVIDER` is off and there is no Anthropic key in the sandbox. The estimate, at Haiku 5.5 prices ($0.10 / $0.50 per million tokens) and `fx.ngn_per_usd` 1,450:
- one photo ≈ 4,500 input and 600 output tokens ≈ **₦1.1**;
- a 3-page PDF ≈ **₦2.1**.

The average and p95 can be read from `ai_usage` (`purpose='vision'`) after the 20-photo sandbox run in §6.

## 3. Deviations

- **Wireframe wording replaced** (accurate versions; please update the wireframes):
  - "money moves only when you say yes" and "the agent only gets it as you approve each item" → the held-safe text (review I);
  - the website "Where we deliver" dots and "such as Itam and Akpan Andem" → "Across Uyo. Your agent buys each item wherever the price is right." (review B);
  - Help "Each purchase shows where it was bought" → removed (review B);
  - Help "same day when you order early enough" → "next day … same-day delivery is coming soon" (the float gate is closed until Phase 3);
  - how-it-works step 3 now states the 5%/₦200 automatic rule and the 10-minute skip (review G);
  - "Food budget" → "Shopping budget".
- **Tracking:** the dashed line runs from the agent to the delivery pin only (review D).
- **Media references:** chat, note and purchase media are stored as a foreign key to the `media` table (which holds the `public_id`) rather than a raw `public_id` column.
- **Markets:** `markets.is_active` is kept next to the new `status`. A check constraint keeps them equal, so older code keeps working.
- **Checkout name:** optional now. The confirm wireframe has no name field.
- **Voice note for the agent:** it is recorded before the server order exists, so it is held in memory and uploaded on the delivery-spot step. After a page reload it must be recorded again.
- **PDF and HEIC originals** are not stored, only the JPEG pages (keeps CLAUDE.md rule 10's image types).
- **Photo reading** runs inside the request (like voice notes), not as a job: a few seconds behind a "Reading your list…" state.

### Founder review (2026-12-03), applied in this PR
- **Website and app on separate hosts** (`runns.ng` and `app.runns.ng`), one Vercel project. `proxy.ts` routes by host using `NEXT_PUBLIC_SITE_URL` and `NEXT_PUBLIC_APP_URL`. Steps for when the domain is live: `deploy/vercel/README.md` and `docs/runbooks/switch-domain.md`.
- **The delivery-spot map is visible and draggable.** The sheet is capped below the map.
- **Real-time delivery is the default.** "As soon as possible" comes first while ordering is open (`orders.now_hours`) and the float check passes. "Book ahead" offers scheduled slots. The "same-day delivery is coming soon" text is gone. CLAUDE.md rule 19 is amended.
  - Until Phase 3 the float gate is open, because no money moves yet.
  - **Phase 3 must install the balance gate** (`app/orders/float_gate.py`, `BalanceGate`) before payments go live.
- **The fallback map covers all of Nigeria** (`map/ng`, zoom 15).
- **Production pricing fix** (2026-12-04): run the seed on production (Render → Shell: `python -m app.cli seed`). It adds the missing walker fee rule and the Phase 2.1 settings. Also load prices (`python -m app.cli import-prices <csv>`): the price list in production is empty. Quotes no longer fail on a missing vehicle fee: that vehicle is just left out.
- **Favourites:** "Set Home" / "Set Office" save the current pin, place name and landmark after a confirm sheet; a pencil updates them. Each new order first asks "Deliver to a saved place?".
- **Address search results can be tapped** (they were under the sheet).

## 4. Decisions needed

1. **Markets live at launch:** Itam and Akpan Andem are active (seeded). Which others should be verified?
2. **Map hosting:** create the public R2 bucket `runns-map` (with CORS for the web origin), run `make map-tiles` then `make map-upload`, and set `NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL`. Until then there is no map fallback.
3. **Legal:** the company legal name, plus the privacy and terms text.
4. **Hours for "as soon as possible":** set to 07:00–17:00 (`orders.now_hours`). Change them in settings to match market hours.
5. **Walker speed limit:** 15 km/h will flag walkers who take a keke between shops. Flags only go to review. Tune it after real data.

## 5. Suggested design changes

- **System design:**
  - add the shopping-area model (matched agent's market + 1 km), the automatic approval tolerance and skip-on-expiry, and the markets registry;
  - M1 should unlock on agent GPS inside the shopping area (not a single-market geofence);
  - rules 20 and 21 have already been amended in CLAUDE.md.
- **Wireframes:**
  - website-home, -help and -how-it-works: the wording in §3;
  - customer-confirm: no name field (matches the build);
  - add screens for: the empty agent state, the vehicle-change sheet, "We couldn't read this clearly", the Items sheet, the note-for-agent sheet, voice bubbles in chat, and admin Order chats and Markets.

## 6. Known issues and tech debt

- **Not yet checked on real phones and services:**
  - camera scanning on Android Chrome and iOS Safari;
  - installing to the home screen;
  - the Call-agent handoff to the dialer;
  - a Lighthouse run on 3G;
  - 20 real list photos with an Anthropic key (for the cost average and p95);
  - `make import-markets` and `make import-places` against Overpass in production.
- **Not covered by automated tests:**
  - voice recording in chat and in the note (the recorder needs a real microphone);
  - the live camera preview: the tests use the gallery and file inputs. The fake-camera path is coded but not asserted.
- **Phase 4 seams:** chat media pruning in Cloudinary (rows are kept and originals pruned at 180 days); `AgentDirectory`, `AssignmentLookup` and the dwell feed are stubs.
- **Pricing on a fresh deploy:** the pricing page caches the fees for an hour; a brand-new deploy without API access at build time falls back to fetching in the browser.

## 7. Config, secrets and setup added

- **Web env:**
  - `NEXT_PUBLIC_COMPANY_LEGAL_NAME`
  - `NEXT_PUBLIC_SITE_URL`
  - `NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL` (`.../ng/style.json`)
- `NEXT_PUBLIC_APP_URL` (the app's host, once the domain is live)
- **API env:**
  - `S3_BUCKET_MAP` (public map bucket)
  - `OVERPASS_URL`
  - `GOOGLE_PLACES_API_KEY` (optional)
  - `GEOCODER_PROVIDER` / `LOCATIONIQ_API_KEY` (optional, off)
- **Settings:** about 40 new keys (markets, agents, popular items, quote, ETA, float, approvals, fraud, parsing, voice, tracking, chat, saved places, site, features); all seeded. `features.order_chat` is now on (set by the migration).
- **Dependencies:**
  - API: `pillow`, `pillow-heif`, `pypdfium2`;
  - web: `pmtiles`, `@protomaps/basemaps` (dev).
- **Commands:** `make import-markets`, `make import-places`, `make map-tiles`, `make map-upload`, `uv run python scripts/dump_public_fees.py`.
- **After deploy:**
  - `make seed` (new settings);
  - `make import-markets` and `make import-places`;
  - verify markets in admin → Markets;
  - watch admin → Order chats.

## 8. Ready for the next phase

- **Phase 3 (money)** can rely on:
  - `FloatGate` to replace `ClosedFloatGate`;
  - approval deltas and skipped items stored in kobo, ready for journals;
  - tracking's held and released amounts, which then come from the ledger.
- **Phase 4 (agents)** plugs in:
  - the real `AgentDirectory.candidates` (online, verified, live position);
  - `AssignmentLookup` (agent card, position, the phone number for calls);
  - agent-side `Purchases.record` and `request`;
  - feeding `record_agent_dwell` from agent GPS;
  - the agent chat role.

Phase 2.1 is ready for review. Share docs/handoff/phase-2.1-handoff.md with claude.ai for the next prompt.
