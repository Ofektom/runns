# Phase 2.2 handoff · Google Maps (option D)

For: claude.ai (via the founder)
Status: Complete (Google stays off until the founder follows the switch-on checklist in §7)
PR: see the PR from `feat/phase-2.2-google-maps` into dev · CI: see the PR
Spec: docs/specs/phase-2.2-google-maps.md

## 1. What was built
- **Switches** (`app/catalog/seed_data.py`): `maps.provider` (location screen) and `maps.tracking_provider` (tracking), both `osm` by default, plus `maps.search_bias_m` (15 km), `maps.search_debounce_ms` (400), `maps.search_min_chars` (3), `maps.road_snap_m` (150), `maps.street_step_m` (500), `maps.street_arrive_m` (300), `maps.street_min_seconds` (120), `maps.daily_caps`, `orders.landmark_min_chars` (5), `pricing.maps_cost_kobo` (0) and `telemetry.max_per_ip_hour` (600). `/v1/public/config` returns a `maps` block. A mistyped provider value counts as `osm`.
- **Google in the browser** (`web/lib/maps/google.ts`, `web/lib/maps/provider.ts`): the Maps JS script is added only on a screen whose provider is `google` and when a browser key is set. A screen falls back to OpenStreetMap for the rest of its session on any of these: `gm_authFailure`, a script error, an 8 s timeout, `OVER_QUERY_LIMIT` / `REQUEST_DENIED` / 403 / 429, or a cap listed in `caps_reached`. Each fallback is reported.
- **Location screen** (`components/app/screens/location-screen.tsx`, `components/map/google-pin-picker.tsx`, `components/app/screens/google-search.tsx`):
  - a Google map with a fixed centre pin;
  - Places Autocomplete (New) with one session token per search, Nigeria only, a 15 km bias around the pin (else Uyo);
  - Place Details asks for `location` and `formattedAddress` only;
  - a Geocoding call after the map stops moving fills the new editable **Address** field, unless the customer has typed one;
  - the suggestions show "Powered by Google".
- **Landmark required:** the "Choose your agent" button stays disabled until the landmark has at least 5 characters. The API refuses a web order without one (`invalid_details`). WhatsApp orders are unchanged.
- **Storage** (migration `0009_address_text`):
  - `orders.address_text` and `orders.place_id` are added;
  - `customer_places.place_id` is added;
  - `customer_places.place_name` is renamed to `address_text`.
  - Coordinates are always the customer's own pin.
- **Tracking:**
  - the map follows `maps.tracking_provider` (`components/map/google-tracking-map.tsx`, else the MapLibre map);
  - the landmark appears first, with the confirmed address under it;
  - the order chat header shows the landmark;
  - the street line "<agent> is on <street>" is shown when known.
- **Street line** (`app/orders/street.py`):
  - With `osm`, it uses the nearest named road in our places list within 150 m (a PostGIS query).
  - With `google`, it uses Google Geocoding with the server key. It falls back to our list when Google fails or today's geocoding cap is reached.
  - A lookup runs when the agent leaves shopping, every 500 m and once on arrival (within 300 m). There is at most one lookup per order per 2 minutes.
  - The street text is held in process memory only.
- **Counts:** `POST /v1/telemetry/maps` takes Google usage batches and fallbacks. Each count is a daily row in `rate_limits`; no coordinates or text are stored. `GET /v1/admin/maps/today` and the new **Maps today** card on the admin Overview show usage against the caps and the fallbacks by reason.
- **Money:** `pricing.maps_cost_kobo` is a cost line in `pricing.service_fee` (CLAUDE.md rule 17 amended).
- **Keys:**
  - `NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY` (Vercel);
  - `GOOGLE_MAPS_SERVER_KEY` (Render). It replaces `GOOGLE_PLACES_API_KEY`, which is still read as an old name.

## 2. Acceptance criteria
| Criterion (from the spec) | Result | Evidence |
| --- | --- | --- |
| Both on `osm`: no request to Google on any screen | Pass | `e2e/app.spec.ts` (Google request log empty, no script tag) |
| `google` location screen: session token, Essentials fields only, editable address saved | Pass | `e2e/maps.spec.ts` (Google stub at the script URL) |
| Fallback on `OVER_QUERY_LIMIT`: OSM map and list, no Google suggestions, error reported | Pass | `e2e/maps.spec.ts`; admin count in `tests/test_maps.py::test_fallbacks_are_counted_and_shown_to_admins` |
| Nearest named road within 150 m, else none | Pass | `tests/test_maps.py::test_nearest_named_road_within_150_m_else_none` |
| Google throttle: triggers, 1 per 2 minutes, memory only | Pass | `tests/test_maps.py::test_street_line_triggers_and_the_two_minute_limit` |
| `osm` tracking never calls Google | Pass | `tests/test_maps.py::test_osm_tracking_uses_our_list_and_never_calls_google` |
| Google street lookup counts usage and falls back; stops at the daily cap | Pass | `tests/test_maps.py` (two tests) |
| Daily cap listed in config | Pass | `tests/test_maps.py::test_config_defaults_to_osm_everywhere_and_lists_reached_caps` |
| Only `address_text` and `place_id` stored | Pass | `tests/test_maps.py::test_only_the_confirmed_address_and_place_id_are_stored` |
| Keys never logged | Pass | `tests/test_maps.py` (captured logs scanned for the key) |
| Unit economics with a non-zero maps cost: ₦200 ± ₦10 | Pass | `tests/test_pricing.py::test_maps_cost_is_passed_on_and_the_margin_holds` |
| Landmark required (browser and API) | Pass | `e2e/app.spec.ts`, `tests/test_maps.py::test_web_orders_need_a_landmark` |
| Migration with downgrade | Pass | `tests/test_zz_migrations.py` |

Local runs: backend 561 tests, web unit 72, Playwright 33, all passing; ruff, mypy, eslint and tsc are clean.

## 3. Deviations
- **One telemetry endpoint instead of two.** The spec named `POST /v1/telemetry/map-error`. The build uses `POST /v1/telemetry/maps` with `kind: usage | error`, because the daily caps also need usage counts from the browser.
- **Tracking with `google` and the Google stub in e2e.** The Google tracking map is built, and the server-side street throttle is tested. Agent positions only arrive in Phase 4, so the browser test covers the location screen on Google and the fallback. Tracking on Google is covered by the backend tests.
- **WhatsApp orders don't need a landmark.** A pin sent in WhatsApp can't be forced to carry one, so only web orders are checked.

## 4. Decisions needed
- **When to switch on** (default `osm` everywhere): follow §7.
- **`pricing.maps_cost_kobo`** stays at 0 while usage is within Google's free allowance. Raise it when §5 of the spec says so (≈ ₦9 an order at 20k orders a month).

## 5. Suggested design changes
- System design: record that the street line comes from our own places list by default (Google only when `maps.tracking_provider = google`), and that the landmark is required on the web.
- Wireframes (customer-location): add the required marker on the landmark, the editable "Address" field below it, and "Powered by Google" under the search results.

## 6. Known issues and tech debt
- `StreetLines.observe` isn't called by anything yet. Phase 4 calls it when agent positions arrive (leaving shopping, then each position) and calls `forget` when the order ends.
- The street text lives in one process's memory. After a restart it is looked up again at the next trigger. That's acceptable on one Render instance; a VPS with several processes would look it up once per process.
- The browser reports usage counts for the caps, so a client that skips reporting isn't counted. Google's console quotas (§7) are the hard limit.

## 7. Config, secrets and setup added
- **Env:**
  - `NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY` (Vercel, Production; redeploy after setting);
  - `GOOGLE_MAPS_SERVER_KEY` (Render, `sync: false`).
  - CI builds with a dummy `e2e-test-key`; tests serve a stub and never reach Google.
- **Settings:** listed in §1. `make seed` (or the production seed) inserts them; the existing values are kept.
- **Switch-on checklist (founder):**
  1. Activate a Google Cloud billing account.
  2. Create the browser key. Restrict it by HTTP referrer to `runns.vercel.app`, `runns.ng`, `app.runns.ng` and localhost, and to the Maps JavaScript API, Places API (New) and Geocoding API.
  3. Create the server key. Restrict it to the Geocoding API and Places API (New), and to Render's outbound IPs.
  4. Set daily quotas: Dynamic Maps 1,000, Geocoding 1,000, Autocomplete 2,000, Place Details 1,000. Set a $20 monthly budget alert. Keep `maps.daily_caps` equal to these quotas.
  5. Put the keys in Vercel and Render, then redeploy the web app.
  6. Smoke test with `maps.provider = google`:
     - search "Ewet Housing", "Ibom Plaza" and "Akpabio Street";
     - drop a pin and check the suggested address;
     - confirm the tracking page still uses the OpenStreetMap map.
  7. Leave `maps.provider = google`. To roll back, set it to `osm`.

## 8. Ready for the next phase
- Phase 4 can feed agent positions into `app/orders/street.py`:
  - call `street_lookup(...)` for the lookup;
  - call `STREET_LINES.observe(...)` with `event="left_shopping"` when shopping ends;
  - call `STREET_LINES.forget(order_id)` when the order ends.
- The agent, rider and admin live maps should use `useMapProvider(screen, "tracking")` and the existing Google and MapLibre tracking maps.
