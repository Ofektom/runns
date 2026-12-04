# Phase 2.2 spec · Google Maps everywhere (behind a switch)

Status: **Draft, waiting for founder approval**
Prompt: founder's "FINAL MAPS DECISION" (items 1–10) and "Rollout" (item 11), 2026-12-04. It replaces all earlier maps notes. The HERE / LocationIQ rotation is dropped.
Branch: `feat/phase-2.2-google-maps` → `dev`

## 1. Goal

**Google is the one maps provider:** maps, address search and street names on every map screen. It ships behind a setting, `maps.provider`, which can be `osm` or `google`:
- **Default `osm`.** Production keeps today's behaviour (OpenFreeMap, our OpenStreetMap places list, pin plus landmark) until Google is verified on the live site.
- **Switching on:** set `maps.provider = google` in admin settings. No redeploy needed.
- **Fallback:** OpenStreetMap stays the automatic fallback when Google fails, hits its quota or reaches a daily cap.

We know it works when:
- With `osm`, no Google script loads and no Google call is made.
- With `google`, every map and search uses Google.
- A simulated 429 or 403 falls back to the OSM map and list for the rest of that screen session, and Google results never appear on the fallback map.
- No Google content is stored beyond what §3.5 allows.

## 2. Scope

**In scope (now)**
1. **A provider-neutral map layer in the web app:**
   - one `MapView` that loads either Google Maps JS or MapLibre/OpenFreeMap;
   - one map instance per screen session; markers move on each poll.
   - It's used by the location screen and the tracking page (`/o/{token}`) now, and is ready for the agent PWA, rider trip and admin live orders when those screens are built (Phases 4 and 5).
2. **Location screen with Google:**
   - Places Autocomplete (New) with session tokens, `includedRegionCodes: ['ng']`, `locationBias` a 15 km circle around the device or pin location, else Uyo centre 5.0377, 7.9128;
   - 400 ms debounce, minimum 3 characters;
   - Place Details with Essentials fields only (`location`, `formattedAddress`);
   - reverse geocoding for "Delivering to …".
3. **Landmark required** on the location screen (at least 5 characters).
   - Shown first on agent screens (Phase 4 screens get it from the order view) and in the order chat header.
   - The customer-confirmed address text appears under it.
4. **Fallback:** on load failure, `OVER_QUERY_LIMIT` / 429 / 403, or the app's own daily cap → OpenFreeMap/MapLibre plus our OSM places list for the rest of that screen session. If tiles also fail → a static card (address and landmark).
   - Logs `map_provider_error` (screen, reason).
   - Today's count appears on the admin Overview.
5. **Server-side Google client** (Geocoding):
   - reverse geocode for the street name on tracking ("Aniekan is on Aka Road");
   - throttle: when the agent leaves shopping, every 500 m out for delivery, and on arrival (within 300 m);
   - at most 1 call per order per 2 minutes;
   - the text is kept in process memory for the order's lifetime only.
   - Phase 4 feeds it agent positions; Phase 2.2 builds and tests the rule.
   - Places Nearby for market suggestions is moved onto this server key (still off by default).
6. **Keys:**
   - `GOOGLE_MAPS_BROWSER_KEY` (`NEXT_PUBLIC_…`, Maps JS + Places, restricted to our domains);
   - `GOOGLE_MAPS_SERVER_KEY` (Geocoding and Places Nearby).
   - Documented in `.env.example`, `render.yaml` (`sync: false`) and `deploy/vercel/README.md`.
   - Keys are never logged.
7. **Money:** a `pricing.maps_cost_kobo` setting (default 0) in the service-fee formula, with the unit-economics test covering it. The cost table is in §5.
8. **Kept:** the 265 OSM names (fallback and admin landmarks), and distance as straight line × road factor (no Routes API).

**Out of scope**
- The agent PWA, rider Trip mode and admin live orders screens themselves (Phases 4 and 5). They'll use the same `MapView`.
- Live agent GPS (Phase 4), so the tracking street text is tested with simulated positions.

## 3. Design

### 3.1 Switch and fallback
- **Setting:** `maps.provider` (`osm` | `google`, default `osm`), returned in `/v1/public/config` as `maps: {provider, daily_caps_hit?}`.
- **Browser:** the web app reads it at runtime, so no redeploy is needed. With `osm`, the Google script tag is never added; a test checks that no request goes to `maps.googleapis.com`.
- **Fallback triggers:**
  - Maps JS `gm_authFailure`, or a script load error;
  - Places or Geocoding returning `OVER_QUERY_LIMIT`, `REQUEST_DENIED`, 403 or 429;
  - a tile load timeout (8 s);
  - the server reporting a daily cap reached.

  Each one switches that screen to MapLibre plus our places list for the rest of the screen session, and posts `POST /v1/telemetry/map-error {screen, reason}`. That endpoint is rate-limited and stores a count per day (no personal data).
- **No mixing:** Google suggestions are cleared the moment the fallback starts. The fallback search only shows our own list.

### 3.2 Search (Google)
- Autocomplete (New) through the Maps JS Places library (`AutocompleteSuggestion.fetchAutocompleteSuggestions`), with:
  - one `AutocompleteSessionToken` per search;
  - `includedRegionCodes: ['ng']`;
  - `locationBias` circle 15,000 m (`maps.search_bias_m`) around the pin or device location, else Uyo centre;
  - 400 ms debounce (`maps.search_debounce_ms`), at least 3 characters (`maps.search_min_chars`).
- **Picking a suggestion:** Place Details (New) with fields `location,formattedAddress` only, which closes the session. The map moves to the location, and the address text goes into an editable "Address" field the customer confirms.
- **Google's attribution:** shown inline, as its terms require.

### 3.3 Reverse geocoding
- **Location screen:** after the map stops moving (debounced), one Geocoding request (browser key) fills the address suggestion when the customer hasn't typed one.
- **Tracking:** server-side, by the rules in §2.5.

### 3.4 Landmark
- The landmark field is required, at least 5 characters (`orders.landmark_min_chars`). "Choose your agent" stays disabled until it's filled, with a hint.
- The order view returns `landmark` first, then `address_text`. The chat header shows the landmark.

### 3.5 What we store
**Orders:**
- `delivery_point` (the customer's pin);
- `place_id` (Google, when a suggestion was picked);
- `address_text` (the address the customer confirmed, editable, max 200 characters);
- `landmark`.

**Saved places:** the same fields.

**Nothing else from Google is stored:** no Google coordinates (the pin is ours, set by the customer), no names, and no geocoding results in the database. The tracking street text lives only in API process memory, keyed by order, and is dropped when the order ends.

**Migration 0009:** `orders.place_id`, `orders.address_text`, `customer_places.place_id`, `customer_places.address_text`. `customer_places.place_name` (from 0008) becomes the customer-confirmed address text, so no Google name is kept.

### 3.6 Cost controls (Google Cloud console; steps in the handoff)
1. **Browser key:** restricted to HTTP referrers (`runns.vercel.app`, `runns.ng`, `app.runns.ng`, localhost for development) and to the Maps JavaScript API, Places API (New) and Geocoding API.
2. **Server key:** restricted to the Geocoding API and Places API (New), with an IP restriction (Render's outbound IPs; the handoff says how to find them).
3. **Daily quotas:** Dynamic Maps 1,000/day, Geocoding 1,000/day, Autocomplete 2,000/day, Place Details 1,000/day. A cap that's hit gives 429, and the app falls back to OSM.
4. **Budget alert** at $20/month.
5. **App-side caps:** `maps.daily_caps` in settings mirrors these, counted per day in Postgres (`rate_limits`), so the app falls back before Google refuses.

## 4. Tests
- **`osm`:** no Google script and no Google request (Playwright request log); the map and search are as today.
- **`google`:** a stubbed Google Maps JS and Places library (a test double served at the Google script URL in Playwright) is used on the location and tracking screens; search goes through Autocomplete with a session token; picking a result calls Details with only the two Essentials fields.
- **Fallback:** a simulated 429 / `OVER_QUERY_LIMIT` switches to MapLibre plus the OSM list for the session; Google suggestions are never rendered on the fallback map; `map_provider_error` is posted and counted.
- **Backend:**
  - the reverse-geocode throttle (leaving shopping, 500 m steps, arrival at 300 m, 1 per 2 minutes);
  - the street text kept only in memory;
  - the daily cap counter;
  - no Google text in database rows except `address_text` and `place_id` (a scan after a Google-flow checkout);
  - keys never logged (log capture);
  - the unit-economics test with a non-zero `pricing.maps_cost_kobo`.
- **Landmark required:** the browser test and the API validation both enforce it.

## 5. Cost estimate

**Prices:** Google's public price list as of 2026-12:
- each Essentials product gets 10,000 free calls a month;
- Dynamic Maps $7 per 1,000 after that;
- Geocoding and Place Details Essentials $5 per 1,000;
- Autocomplete is free when the search ends in a Place Details call.

The exchange rate is the `fx.ngn_per_usd` setting (1,450 today).

**Assumed calls per order:**
- **Map loads ≈ 8:** location screen 1, customer tracking 3, agent PWA 2, rider 1, admin 1.
- **Place Details ≈ 1.**
- **Geocoding ≈ 9:** one on the location screen, plus the tracking street text: leaving shopping 1, about 6 at 500 m steps over a typical 3 km delivery, arrival 1.

| Orders / month | Map loads | Geocoding | Details | Cost (USD) | Cost (NGN) | Per order |
| --- | --- | --- | --- | --- | --- | --- |
| 100 | 800 | 900 | 100 | $0 | ₦0 | ₦0 |
| 1,000 | 8,000 | 9,000 | 1,000 | $0 | ₦0 | ₦0 |
| 3,000 | 24,000 | 27,000 | 3,000 | ≈ $183 | ≈ ₦265,000 | ≈ ₦88 |
| 10,000 | 80,000 | 90,000 | 10,000 | ≈ $890 | ≈ ₦1,290,000 | ≈ ₦129 |

**Notes:**
- The daily caps in §3.6 (1,000 map loads and 1,000 geocodes a day, about 30,000 a month) mean that from about 3,000 orders a month, busy days will reach the cap and fall back to OSM. Above about 1,000 orders a month, raise the caps and set `pricing.maps_cost_kobo` to the real cost per order (≈ ₦90–₦130), which the service fee then passes to the customer.
- The tracking street text is the largest single cost after map loads. If a 1 km step is enough, geocoding halves.

## 6. Conflicts with CLAUDE.md and how I'd resolve them

1. **"Kept in memory/Redis":** rule 21 says no Redis. Default: process memory in the API (Render runs one instance). After a restart the street text is simply looked up again within the 2-minute throttle.
2. **Service fee:** rule 17 lists the service-fee parts. Adding `pricing.maps_cost_kobo` changes that list. Default: amend rule 17 to include "+ maps cost per order (default 0)". With 0 the ₦200 ± ₦10 margin is unchanged.
3. **Rule 20 (tracking):** no conflict. Tracking still polls every 10 s, and Google only draws the map.

## 7. Risks and open questions
1. **Google needs an active billing account** even inside the free allowance. The daily caps and budget alert are the guard against a surprise bill.
2. **Google's coverage of Uyo addresses** (e.g. "Akpabio Street") is to be checked in the smoke test before switching on.
3. **Agent PWA, rider and admin maps:** their map loads only start in Phases 4 and 5, so early months will cost less than the table.

## 8. Estimate
About 3–4 days:
1. setting and config;
2. `MapView` provider layer with the Google loader and fallback;
3. location screen search, reverse geocoding and required landmark;
4. tracking map;
5. migration 0009 and the API fields;
6. server geocoding throttle and daily cap counter;
7. error telemetry and the admin Overview count;
8. cost setting and the unit-economics test;
9. tests;
10. docs and the handoff checklist.
