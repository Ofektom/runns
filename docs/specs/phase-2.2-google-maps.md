# Phase 2.2 spec · Google on the location screen (behind switches)

Status: **Approved 2026-12-04 by the founder (option D); building**
Prompt: founder's "FINAL MAPS DECISION" (items 1–11, 2026-12-04), amended by item 12 ("Cost decision", option D from the claude.ai cost analysis). The HERE / LocationIQ rotation is dropped.
Branch: `feat/phase-2.2-google-maps` → `dev` (starts from PR #30)

## 1. Goal

**Google is used only where it adds the most: the customer's location screen.** That covers the map, address search (Places Autocomplete New) and the address of the pin (Geocoding).

**Tracking and every live map stay on OpenFreeMap/MapLibre:** the customer's `/o/{token}`, and later the agent PWA, rider trip and admin live orders. The street line ("Aniekan is on Aka Road") comes from our own named-roads list.

Two settings switch providers without code changes or redeploys:

| Setting | Values | Default | Controls |
| --- | --- | --- | --- |
| `maps.provider` | `osm` \| `google` | `osm` | The location screen: map, search, pin address |
| `maps.tracking_provider` | `osm` \| `google` | `osm` | Tracking and every agent/rider/admin live map, and where the street line comes from |

**Production stays on `osm` for both** until Google is checked on the live site (checklist in §7). After that, `maps.provider = google`. OSM remains the automatic fallback whenever Google fails or a cap is reached, and setting it back to `osm` rolls back.

We know it works when:
- With both on `osm`, no Google script loads and no Google call is made.
- With `maps.provider = google`, the location screen uses Google and tracking still uses OSM.
- A simulated 429 falls back to OSM for that screen session, and Google results never show on the OSM map.
- Nothing from Google is stored beyond the place ID and the address the customer confirmed.

## 2. Scope

**In scope (now)**
1. **A provider-neutral `MapView`:** Google Maps JS or MapLibre, chosen by the setting for that screen. One map instance per screen session; markers move on each poll.
2. **Location screen with `maps.provider = google`:**
   - Google map;
   - Places Autocomplete (New) with session tokens, `includedRegionCodes: ['ng']`, `locationBias` a 15 km circle around the device or pin, else Uyo centre 5.0377, 7.9128;
   - 400 ms debounce, minimum 3 characters;
   - Place Details with Essentials fields only (`location`, `formattedAddress`);
   - Geocoding for the address of the pin (debounced after the map stops moving).
3. **Landmark required** (at least 5 characters) on the location screen. It's shown first on agent screens (from the order view, Phase 4) and in the order chat header; the customer-confirmed address text appears under it.
4. **Tracking map (`/o/{token}`)** on `maps.tracking_provider`:
   - with `osm`: OpenFreeMap/MapLibre showing our own delivery pin, the landmark and the address text the customer confirmed (their text, not Google content);
   - with `google`: a Google map, and the throttled Geocoding below.
5. **The street line ("<agent> is on <road>"):**
   - `osm`: the nearest named road in our places list within 150 m (`maps.road_snap_m`), else nothing. This is a PostGIS query, with no external call.
   - `google`: Geocoding (server key), throttled. It runs when the agent leaves shopping, every 500 m out for delivery, and on arrival (within 300 m), at most 1 per order per 2 minutes. The text is kept in API process memory for the order's lifetime only.
   - Phase 4 feeds agent positions; Phase 2.2 builds and tests both rules with simulated positions.
6. **Fallback:** on load failure, `OVER_QUERY_LIMIT` / 429 / 403, or the app's own daily cap → OpenFreeMap/MapLibre plus our OSM places list for the rest of that screen session. If tiles also fail → a static card. Google suggestions are cleared and never shown on the fallback map. `map_provider_error` (screen, reason) is logged and counted per day, and today's count appears on the admin Overview.
7. **Keys:**
   - `NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY` (Maps JS + Places + Geocoding from the browser, restricted to our domains);
   - `GOOGLE_MAPS_SERVER_KEY` (Geocoding for tracking when `tracking_provider = google`, and Places Nearby for market suggestions, still off by default; it replaces `GOOGLE_PLACES_API_KEY`).
   - Documented in `.env.example`, `render.yaml` (`sync: false`) and `deploy/vercel/README.md`. Keys are never logged.
8. **Money:** a `pricing.maps_cost_kobo` setting (default 0) in the service-fee formula, with the unit-economics test covering it.
9. **Kept:** the 265 OSM names (fallback, the street line, admin landmarks), and distance as straight line × road factor (no Routes API).

**Out of scope:** the agent PWA, rider and admin live-order screens themselves (Phases 4 and 5; they'll use `MapView` with `tracking_provider`), and live agent GPS (Phase 4).

## 3. Design

### 3.1 Switches and fallback
- `/v1/public/config` returns `maps: {provider, tracking_provider, caps_reached: string[]}`. The web app reads it at runtime.
- **No Google loading under `osm`:** the Google script tag is added only when the screen's provider is `google`.
- **Fallback triggers:**
  - Maps JS `gm_authFailure`, or a script load error;
  - Places or Geocoding answering `OVER_QUERY_LIMIT`, `REQUEST_DENIED`, 403 or 429;
  - an 8 s load timeout;
  - a cap listed in `caps_reached`.
- **On fallback:** that screen uses MapLibre plus our list for the session, and posts `POST /v1/telemetry/map-error {screen, reason}`. That endpoint is rate-limited, stores only a count per day and reason, and holds no personal data.
- **App-side daily caps:** `maps.daily_caps` mirrors the console caps, counted in Postgres (`rate_limits`) when the browser reports a call batch, so the app falls back before Google refuses.

### 3.2 Search and the address of the pin (location screen, Google)
- Autocomplete (New) via the Maps JS Places library (`AutocompleteSuggestion.fetchAutocompleteSuggestions`) with one `AutocompleteSessionToken` per search.
- Picking a suggestion calls Place Details (New) with `fields: ['location', 'formattedAddress']`, which closes the session (so the autocomplete requests are free). The map moves there.
- The formatted address pre-fills an editable "Address" field. What the customer confirms is theirs, and is what we store.
- After a pin drag (debounced), one Geocoding call suggests the address text if the customer hasn't typed one.
- Google's attribution is shown as its terms require.

### 3.3 What we store
- **Orders and saved places:** the customer's pin (our coordinates), `place_id` (when a Google suggestion was picked), `address_text` (customer-confirmed, editable, max 200 characters) and `landmark`.
- **Not stored:** no Google coordinates, names or geocoding results in the database. The `google` tracking street text lives only in API memory.
- **Migration 0009:**
  - adds `orders.place_id` and `orders.address_text`;
  - adds `customer_places.place_id`;
  - renames `customer_places.place_name` (from 0008) to `address_text` (customer-confirmed).

### 3.4 The street line from our list (`osm`)
`SELECT name FROM places WHERE kind = 'road' AND ST_DWithin(point::geography, :agent, 150) ORDER BY distance LIMIT 1`. Uses the same triggers as the Google throttle (leaving shopping, 500 m steps, arrival) so the line doesn't flicker. No result → no street line.

### 3.5 Google Cloud console (steps in the handoff)
1. **Browser key:** HTTP referrers `runns.vercel.app`, `runns.ng`, `app.runns.ng`, localhost; APIs: Maps JavaScript, Places (New), Geocoding.
2. **Server key:** Geocoding and Places (New); restricted to Render's outbound IPs.
3. **Daily quotas:** Dynamic Maps 1,000/day, Geocoding 1,000/day, Autocomplete 2,000/day, Place Details 1,000/day.
4. **Budget alert:** $20/month.

## 4. Tests
- **Both on `osm`:** no request to `maps.googleapis.com` on any screen (Playwright request log); behaviour as today.
- **`maps.provider = google`, `tracking_provider = osm`:**
  - the location screen uses the Google stub (a test double served at the Google script URL), with autocomplete session tokens and Details asking only for `location,formattedAddress`;
  - the tracking page makes no Google request and shows our pin, landmark and confirmed address.
- **`tracking_provider = google`:** tracking uses the Google stub, and the server Geocoding throttle applies.
- **Fallback:** a simulated 429 / `OVER_QUERY_LIMIT` switches to MapLibre plus the OSM list; Google suggestions never render on the fallback map; the error is posted and counted on the admin Overview.
- **Backend:**
  - the nearest named road within 150 m, or none;
  - the Google throttle (triggers, 1 per 2 minutes, memory only);
  - the daily cap counter;
  - no Google text in database rows beyond `address_text` and `place_id` (a scan after a Google-flow checkout);
  - keys never logged;
  - unit economics with a non-zero `pricing.maps_cost_kobo`.
- **Landmark required:** the browser test and the API validation both enforce it (`invalid_details`).

## 5. Cost

**Prices:** Google's public list (2026-12). Every Essentials product has 10,000 free calls a month.

| Product | 10,000–100,000 a month | Above 100,000 |
| --- | --- | --- |
| Dynamic Maps | $7 per 1,000 | $5.60 per 1,000 |
| Geocoding | $5 per 1,000 | $4 per 1,000 |
| Place Details Essentials | $5 per 1,000 | $4 per 1,000 |
| Autocomplete | free when it ends in a Details call | free |

The exchange rate is `fx.ngn_per_usd` (1,450).

**Calls per order:**
- **D**, tracking on OSM (the default after Google is switched on for the location screen): 1 map load, 1 Geocoding call, 0.5 Place Details.
- **A**, tracking on Google: 8 map loads (location 1, customer tracking 3, agent 2, rider 1, admin 1), 9 Geocoding calls (pin 1, plus tracking: leaving shopping 1, about 6 at 500 m steps, arrival 1), and 1 Place Details.

| Orders / month | D: USD | D: NGN | D: per order | A: USD | A: NGN | A: per order |
| --- | --- | --- | --- | --- | --- | --- |
| 100 | $0 | ₦0 | ₦0 | $0 | ₦0 | ₦0 |
| 1,000 | $0 | ₦0 | ₦0 | $0 | ₦0 | ₦0 |
| 3,000 | $0 | ₦0 | ₦0 | ≈ $183 | ≈ ₦265,000 | ≈ ₦88 |
| 10,000 | $0 | ₦0 | ₦0 | ≈ $890 | ≈ ₦1.29M | ≈ ₦129 |
| 20,000 | ≈ $120 | ≈ ₦174,000 | ≈ ₦9 | ≈ $1,786 | ≈ ₦2.59M | ≈ ₦129 |

- **D stays inside Google's free allowance up to about 10,000 orders a month.** The daily caps (1,000 map loads a day, about 30,000 a month) are never reached under D before about 30,000 orders a month.
- **Under A,** the caps are reached from about 3,000 orders a month on busy days, and the app falls back to OSM. Raise the caps and set `pricing.maps_cost_kobo` to the real cost per order before switching tracking to Google at volume.
- **Trade-off of D:** the street line only names roads that OpenStreetMap has named. Main roads such as Oron Road and Aka Road are named; unnamed side streets near the gate show no street line. If customers complain, `maps.tracking_provider = google` switches tracking, and the cost follows column A.

## 6. Conflicts with CLAUDE.md and how I'd resolve them
1. **"Memory/Redis"** (only used when `tracking_provider = google`): rule 21 says no Redis. Default: process memory in the API (Render runs one instance; after a restart the street line is looked up again within the throttle).
2. **Service fee:** rule 17 lists the service-fee parts. Adding `pricing.maps_cost_kobo` changes that list. Default: amend rule 17 to add "+ maps cost per order (default 0)". With 0 the ₦200 ± ₦10 margin is unchanged.

## 7. Switch-on checklist (also in the handoff)
1. Billing account active.
2. Both keys restricted as in §3.5.
3. Daily quotas and the $20 budget alert set.
4. `NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY` on Vercel (redeploy once).
5. Smoke test on the live site with `maps.provider = google` set for a test session:
   - search "Ewet Housing", "Ibom Plaza", "Akpabio Street";
   - drop a pin and check the suggested address;
   - open a tracking page and confirm it still uses the OSM map.
6. Set `maps.provider = google` in admin settings. Rollback: set it back to `osm`.

## 8. Risks and open questions
1. **Google needs an active billing account** even inside the free allowance. The caps and the budget alert are the guard.
2. **Google's coverage of Uyo addresses** (e.g. "Akpabio Street") is checked in the smoke test before switching on.
3. **The admin Overview card is new** (the Overview is otherwise empty until Phase 5).

## 9. Estimate
About 2–3 days:
1. settings and config;
2. `MapView` with the Google loader and fallback;
3. location screen search, pin address and required landmark;
4. tracking on the setting, plus the street line from our list;
5. migration 0009 and the API fields;
6. Google tracking throttle and daily caps;
7. error telemetry and the Overview count;
8. cost setting and the unit-economics test;
9. tests;
10. docs and the checklist.
