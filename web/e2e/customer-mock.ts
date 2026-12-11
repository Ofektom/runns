import { readFileSync } from "node:fs";
import { join } from "node:path";

import type { Page, Route } from "@playwright/test";

import { API } from "./mock-api";

/** An in-memory stand-in for the customer API (shapes from backend/openapi.json, Phase 2.1). */

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Credentials": "true",
  "Access-Control-Allow-Headers": "content-type, x-requested-with",
  "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE, OPTIONS",
};

export const FEES = JSON.parse(readFileSync(join(__dirname, "fixtures", "fees.json"), "utf8")) as {
  shopping: Array<{ label: string; amount_kobo: number }>;
  delivery: Record<string, Array<{ label: string; amount_kobo: number }>>;
  example: Record<string, number | string>;
  prelaunch_notice: boolean;
};

function reply(route: Route, status: number, body: unknown) {
  const origin = route.request().headers()["origin"] ?? "*";
  return route.fulfill({
    status,
    headers: { ...CORS, "Access-Control-Allow-Origin": origin, "Content-Type": status >= 400 ? "application/problem+json" : "application/json" },
    body: JSON.stringify(body),
  });
}

const GARRI = "00000000-0000-0000-0000-00000000000a";
const UGWU = "00000000-0000-0000-0000-00000000000b";
export const FAR_LAT = 5.075;

const AGENTS = [
  { ref: "sample-aniekan", first_name: "Aniekan E.", initials: "AE", rating_tenths: 49, completed_orders: 212, distance_m: 600, badge: "Gold", is_sample: true, delivery_m: 1200 },
  { ref: "sample-idara", first_name: "Idara U.", initials: "IU", rating_tenths: 48, completed_orders: 96, distance_m: 2400, badge: null, is_sample: true, delivery_m: 2600 },
];

/** Delivery fee for a road distance, from the seeded bands in the fixture. */
function band(vehicle: string, metres: number): number {
  const bands = FEES.delivery[vehicle];
  const edges = [2000, 4000, 7000]; // the same distance bands for every vehicle
  const i = edges.filter((edge) => metres >= edge).length;
  return bands[i].amount_kobo;
}

export type MockOptions = {
  expireQuoteOnce?: boolean;
  mapTiles?: "blocked" | "stub" | "fallback";
  readUnclear?: boolean;
  /** Phase 2.2: serve a Google Maps stub and set maps.provider = google ("quota" fails searches with OVER_QUERY_LIMIT). */
  google?: "off" | "ok" | "quota";
  /** Phase 3: payments live with Paystack (a stubbed InlineJS popup that "pays" at once). */
  paystack?: boolean;
  /** Phase 3: places an admin added, found by the location search as well as Oron Road. */
  places?: Array<{ name: string; kind: string; lat: number; lng: number }>;
};

/** Paystack InlineJS v2 stand-in: the popup "pays" straight away and calls onSuccess. */
const PAYSTACK_STUB = `window.PaystackPop = class {
  resumeTransaction(code, callbacks) {
    window.__paystackCodes = [...(window.__paystackCodes || []), code];
    setTimeout(() => callbacks && callbacks.onSuccess && callbacks.onSuccess({ reference: "RNP-RN-1001-1-1" }), 50);
  }
};`;

/** A test double for Google Maps JS: records session tokens, autocomplete requests and Details fields. */
function googleStub(mode: "ok" | "quota"): string {
  return `(() => {
  const calls = (window.__googleStub = { mode: ${JSON.stringify(mode)}, tokens: 0, autocomplete: [], fields: [], maps: 0 });
  const tokens = [];
  class LatLng { constructor(a, b) { this.a = a; this.b = b; } lat() { return this.a; } lng() { return this.b; } }
  class Map {
    constructor(el, o) { calls.maps++; this.c = new LatLng(o.center.lat, o.center.lng); this.l = {}; setTimeout(() => this.fire("idle"), 50); }
    addListener(n, f) { (this.l[n] = this.l[n] || []).push(f); }
    fire(n) { (this.l[n] || []).forEach((f) => f()); }
    getCenter() { return this.c; }
    panTo(p) { this.c = new LatLng(p.lat, p.lng); setTimeout(() => this.fire("idle"), 10); }
    setZoom() {}
  }
  class Geocoder { geocode() { return Promise.resolve({ results: [{ formatted_address: "12 Stub Street, Uyo" }] }); } }
  class Marker { setPosition() {} setMap() {} }
  class AutocompleteSessionToken { constructor() { calls.tokens++; tokens.push(this); } }
  const AutocompleteSuggestion = {
    async fetchAutocompleteSuggestions(req) {
      calls.autocomplete.push({ input: req.input, token: tokens.indexOf(req.sessionToken), regions: req.includedRegionCodes, radius: req.locationBias.radius });
      if (calls.mode === "quota") throw new Error("OVER_QUERY_LIMIT: You have exceeded your daily request quota");
      const place = { id: "ChIJstub", location: new LatLng(5.041, 7.921), formattedAddress: "Ewet Housing Estate, Uyo, Akwa Ibom",
        async fetchFields({ fields }) { calls.fields.push(fields); } };
      return { suggestions: [{ placePrediction: { text: { toString: () => "Google: Ewet Housing Estate, Uyo" }, toPlace: () => place } }] };
    },
  };
  window.google = { maps: { Map, Geocoder, Marker, places: { AutocompleteSessionToken, AutocompleteSuggestion } } };
  window.__runnsGoogleReady();
})();`;
}

const STUB_STYLE = { version: 8, sources: {}, layers: [{ id: "land", type: "background", paint: { "background-color": "#e8efe9" } }] };

export async function mockCustomerApi(
  page: Page,
  { expireQuoteOnce = false, mapTiles = "blocked", readUnclear = false, google = "off", paystack = false, places = [] }: MockOptions = {},
) {
  await page.route("https://js.paystack.co/**", (route) =>
    paystack ? route.fulfill({ status: 200, contentType: "text/javascript", body: PAYSTACK_STUB }) : route.abort(),
  );
  // Google is never reached from tests: the script URL serves the stub, everything else fails.
  const googleRequests: string[] = [];
  await page.route(/https:\/\/(maps|places)\.googleapis\.com\/.*/, (route) => {
    googleRequests.push(route.request().url());
    const isScript = route.request().url().startsWith("https://maps.googleapis.com/maps/api/js");
    return google !== "off" && isScript
      ? route.fulfill({ status: 200, contentType: "text/javascript", body: googleStub(google) })
      : route.abort();
  });
  // Tests never depend on public tile services: blocked (the page must fall back), stubbed,
  // or OpenFreeMap down while the self-hosted fallback style works.
  await page.route("https://tiles.openfreemap.org/**", (route) =>
    mapTiles === "stub" ? route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(STUB_STYLE) }) : route.abort(),
  );
  await page.route("https://map.test/**", (route) =>
    mapTiles === "fallback" ? route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(STUB_STYLE) }) : route.abort(),
  );

  const state = {
    order: null as null | Record<string, unknown>,
    pin: { lat: 5.0377, lng: 7.9128 },
    agentDistance: 1900,
    version: 1,
    expired: expireQuoteOnce,
    codes: 0,
    leads: [] as Array<Record<string, unknown>>,
    images: 0,
    checkout: null as null | Record<string, unknown>,
    noteVoice: false,
    status: "awaiting_payment",
    messages: [] as Array<Record<string, unknown>>,
    approvals: [] as Array<Record<string, unknown>>,
    agentAccepted: false,
    decided: [] as string[],
    telemetry: [] as Array<Record<string, unknown>>,
    details: null as null | Record<string, unknown>,
    googleRequests,
    paymentStarted: false,
    refunds: [] as Array<Record<string, unknown>>,
    refundAccount: null as null | Record<string, unknown>,
    report: null as null | Record<string, unknown>, // 4B: the problem reported at the gate
  };
  const far = () => state.pin.lat >= FAR_LAT;

  const options = (basket: number) => {
    const shopping = FEES.shopping[0].amount_kobo;
    const vehicles = far() ? ["walker", "motorbike"] : ["walker", "bicycle", "motorbike"];
    return vehicles.map((v) => {
      const delivery = band(v, far() ? 10_000 : state.agentDistance);
      const service = 20_000 + (state.version - 1) * 1000;
      const fees = shopping + delivery + service;
      return { vehicle: v, label: v[0].toUpperCase() + v.slice(1), shopping_fee_kobo: shopping, delivery_fee_kobo: delivery, service_fee_kobo: service, fees_kobo: fees, total_kobo: basket + fees, best: v === "walker" };
    });
  };

  function makeOrder(details: { items: Array<Record<string, unknown>>; delivery?: { landmark?: string | null } }) {
    const items = details.items.map((i) =>
      i.cap_kobo
        ? { name: String(i.text), kind: "A", cap_kobo: i.cap_kobo, quantity_milli: null, unit: null, est_kobo: null }
        : { name: "Garri, white", kind: "B", cap_kobo: null, quantity_milli: i.quantity_milli, unit: "custard bucket", est_kobo: (340_000 * Number(i.quantity_milli)) / 1000 },
    );
    const basket = items.reduce((s, i) => s + Number(i.cap_kobo ?? i.est_kobo ?? 0), 0);
    return {
      code: "RN-1001",
      status: "quoted",
      run_type: "market",
      channel: "web",
      slot: { key: "morning", date: "2026-12-04" },
      landmark: details.delivery?.landmark ?? null,
      vehicle: null as string | null,
      agent_preference: { kind: "best_match" } as Record<string, string>,
      basket_kobo: basket,
      total_kobo: null as number | null,
      payment_expires_at: null as string | null,
      is_sample: true,
      items,
      eta_minutes: null as number | null,
      agent_note: null as string | null,
      has_voice_note: false,
      quote: { version: state.version, expires_at: new Date(Date.now() + 30 * 60_000).toISOString(), distance_m: far() ? 10_000 : state.agentDistance, blockers: [], notes: [], options: options(basket) },
      quote_token: "qtok",
    };
  }
  const requote = () => {
    const o = state.order as ReturnType<typeof makeOrder>;
    o.quote = { ...o.quote, version: state.version, distance_m: far() ? 10_000 : state.agentDistance, options: options(o.basket_kobo) };
    if (o.vehicle) o.total_kobo = o.quote.options.find((x) => x.vehicle === o.vehicle)?.total_kobo ?? null;
  };

  const tracking = () => {
    const o = state.order as ReturnType<typeof makeOrder>;
    const labels: Record<string, string> = {
      awaiting_payment: paystack ? "Waiting for payment" : "Payment not live yet",
      funded: "Finding your agent",
      shopping: "Shopping · 3 of 4",
      arrived: "Arrived",
    };
    const live = state.status === "shopping" || state.status === "arrived";
    const cancelKind = state.status === "awaiting_payment" ? "unpaid" : state.status === "funded" ? (state.agentAccepted ? "fee" : "free") : "help";
    return {
      code: o.code,
      status: state.status,
      label: labels[state.status] ?? state.status,
      steps_done: { awaiting_payment: 0, funded: 1, shopping: 1 }[state.status] ?? 0,
      live,
      eta_minutes: live ? 45 : null,
      vehicle: o.vehicle,
      agent: live ? { first_name: "Aniekan", initials: "AE", rating_tenths: 49, vehicle: "bicycle" } : null,
      agent_position: null,
      delivery: { lat: state.pin.lat, lng: state.pin.lng, landmark: o.landmark },
      items: o.items.map((i, n) => ({ name: i.name, state: live && n < 3 ? "bought" : "waiting" })),
      items_bought: live ? 3 : 0,
      items_total: o.items.length,
      held_kobo: state.status === "awaiting_payment" ? 0 : o.total_kobo,
      released_kobo: 0,
      total_kobo: o.total_kobo,
      payment_expires_at: o.payment_expires_at,
      approvals: state.approvals.filter((a) => !state.decided.includes(String(a.id))),
      unread: state.messages.filter((m) => m.sender !== "customer" && !m.read).length,
      chat_open: true,
      can_call: live,
      is_sample: true,
      features: { order_live_gps: false, order_chat: true, order_agent_approvals: false },
      can_cancel: cancelKind !== "help",
      cancel_kind: cancelKind,
      delivery_pin: state.status === "arrived" ? "4821" : null,
      agent_last_seen_s: live ? 5 : null,
      can_report: state.status === "arrived" && !state.report,
      has_report: Boolean(state.report),
    };
  };

  await page.route(`${API}/**`, async (route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: { ...CORS, "Access-Control-Allow-Origin": req.headers()["origin"] ?? "*" } });
    const url = new URL(req.url());
    const path = url.pathname;
    const isJson = (req.headers()["content-type"] ?? "").includes("json");
    const body = isJson && req.postData() ? (req.postDataJSON() as Record<string, unknown>) : {};

    if (path === "/v1/public/config") {
      return reply(route, 200, {
        run_types: [
          { key: "market", name: "Market shopping", description: "Fresh food and groceries from markets near you", available: true, form: null },
          { key: "courier", name: "Send a package", description: "Pick up and drop off across Uyo", available: false, form: null },
        ],
        slots: [
          { key: "now", label: "As soon as possible", deliver_by: null, date: "2026-12-03", kind: "now" },
          { key: "today-evening", label: "This evening", deliver_by: "20:00", date: "2026-12-03", kind: "today" },
          { key: "morning", label: "Tomorrow morning", deliver_by: "13:00", date: "2026-12-04", kind: "scheduled" },
        ],
        next_day_cutoff: "21:00",
        same_day_enabled: true,
        now_available: true,
        now_hours: { open: "07:00", close: "17:00" },
        min_basket_kobo: 500_000,
        max_items: 40,
        voice_enabled: true,
        voice_max_seconds: 120,
        note_voice_max_seconds: 60,
        chat_voice_max_seconds: 60,
        max_upload_bytes: 10_485_760,
        tracking_poll_seconds: 10,
        chat_poll_seconds: 10,
        rematch_distance_m: 1000,
        otp_resend_seconds: 60,
        maps: {
          provider: google === "off" ? "osm" : "google",
          tracking_provider: "osm",
          caps_reached: [],
          search_bias_m: 15_000,
          search_debounce_ms: 400,
          search_min_chars: 3,
          landmark_min_chars: 5,
        },
        privacy_version: "2026-12-draft",
        features: { order_live_purchases: false, order_chat: true, order_live_map: false, order_live_gps: false, order_real_agents: false, order_agent_approvals: false },
      });
    }
    if (path === "/v1/public/fees") return reply(route, 200, FEES);
    if (path === "/v1/public/popular") return reply(route, 200, [{ name: "Pepper", item_id: "p1" }, { name: "Onions", item_id: "p2" }, { name: "Stockfish", item_id: "p3" }]);
    if (path === "/v1/locations/resolve") {
      const inZone = Number(body.lat) < 5.5;
      return reply(route, 200, { in_zone: inZone, place: inZone ? (Number(body.lat) >= FAR_LAT ? "Shelter Afrique" : "Ewet Housing Estate") : null });
    }
    if (path === "/v1/places/search") {
      const q = (url.searchParams.get("q") ?? "").toLowerCase();
      const all = [{ name: "Oron Road", kind: "road", lat: 5.03, lng: 7.93 }, ...places];
      const hits = all.filter((p) => p.name.toLowerCase().includes(q.slice(0, 3)));
      return reply(route, 200, hits.map((p) => ({ ...p, distance_m: 900 })));
    }
    if (path === "/v1/places/reverse") return reply(route, 200, null);
    if (path === "/v1/orders/nearby") {
      return reply(route, 200, Number(url.searchParams.get("lat")) >= FAR_LAT ? { count: 2, nearest_m: 9_800 } : { count: 6, nearest_m: 600 });
    }
    if (path === "/v1/leads") {
      state.leads.push(body);
      return reply(route, 201, { saved: true });
    }
    // Garri in Uyo's units: by the custard bucket (the usual one) or by the cup, each priced on its own.
    const garriUnits = [
      { name: "custard bucket", price_kobo: 310_000 },
      { name: "cup", price_kobo: 30_000 },
    ];
    if (path === "/v1/catalog/items") return reply(route, 200, { items: [{ id: GARRI, slug: "garri-white", name: "Garri, white", unit: "custard bucket", units: garriUnits, category: "staples", price_kobo: 310_000, is_sample: true }] });
    if (path === "/v1/catalog/estimate") {
      const items = body.items as Array<{ item_id: string; quantity_milli: number; unit: string | null }>;
      return reply(
        route,
        200,
        items.map((i) => {
          const unit = garriUnits.find((u) => u.name === i.unit) ?? garriUnits[0];
          return { item_id: i.item_id, unit: unit.name, unit_price_kobo: unit.price_kobo, est_kobo: Math.round((unit.price_kobo * i.quantity_milli * 1.1) / 1000 / 10_000) * 10_000 };
        }),
      );
    }
    const rows = [
      { line: "garri 2 paint", name: "Garri, white", matched: true, item_id: GARRI, slug: "garri-white", quantity_milli: 2000, unit: "custard bucket", units: garriUnits, cap_kobo: null, unit_price_kobo: 310_000, est_kobo: 680_000, is_sample: true, reason: null },
      { line: "ugwu 1000", name: "Ugwu", matched: true, item_id: UGWU, slug: "ugwu", quantity_milli: null, unit: "bundle", units: [{ name: "bundle", price_kobo: 50_000 }], cap_kobo: 100_000, unit_price_kobo: 50_000, est_kobo: null, is_sample: true, reason: null },
      { line: "tomatoes 2000", name: "tomatoes", matched: false, item_id: null, slug: null, quantity_milli: null, unit: null, units: [], cap_kobo: 200_000, unit_price_kobo: null, est_kobo: null, is_sample: false, reason: null },
      { line: "stockfish head", name: "stockfish head", matched: false, item_id: null, slug: null, quantity_milli: null, unit: null, units: [], cap_kobo: null, unit_price_kobo: null, est_kobo: null, is_sample: false, reason: null },
    ];
    if (path === "/v1/parse/text") {
      // Uyo sells rice by the cup, so "rice 2 mudu" comes back unpriced, keeping its 2 mudu.
      const mudu = { line: "rice 2 mudu", name: "Rice, foreign", matched: false, item_id: null, slug: null, quantity_milli: 2000, unit: "mudu", units: [], cap_kobo: null, unit_price_kobo: null, est_kobo: null, is_sample: false, reason: "unit_mismatch" };
      // Garri by the cup is priced by the cup (never converted from the custard bucket).
      const cups = { line: "garri 10 cups", name: "Garri, white", matched: true, item_id: GARRI, slug: "garri-white", quantity_milli: 10_000, unit: "cup", units: garriUnits, cap_kobo: null, unit_price_kobo: 30_000, est_kobo: 330_000, is_sample: true, reason: null };
      const typed = String(body.text ?? "");
      const local = [...(typed.includes("mudu") ? [mudu] : []), ...(typed.includes("cups") ? [cups] : [])];
      return reply(route, 200, { status: "done", token: null, rows: local.length ? local : rows.slice(0, 3), transcript: null, source: "text", pages: null });
    }
    if (path === "/v1/parse/image") {
      state.images += 1;
      if (readUnclear) return reply(route, 422, { title: "We couldn't read this clearly", status: 422, detail: "Take the photo again in good light, or type your list.", reason: "unclear" });
      const pdf = (req.headers()["content-type"] ?? "").includes("pdf");
      return reply(route, 200, { status: "done", token: null, rows, transcript: null, source: pdf ? "pdf" : "photo", pages: pdf ? 1 : 1 });
    }
    if (path === "/v1/telemetry/maps" && req.method() === "POST") {
      state.telemetry.push(body);
      return route.fulfill({ status: 204, headers: { ...CORS, "Access-Control-Allow-Origin": req.headers()["origin"] ?? "*" } });
    }
    if (path === "/v1/orders" && req.method() === "POST") {
      state.details = body.details as Record<string, unknown>;
      const details = body.details as { items: Array<Record<string, unknown>>; delivery: { lat: number; lng: number; landmark?: string } };
      state.pin = { lat: details.delivery.lat, lng: details.delivery.lng };
      state.order = makeOrder(details);
      return reply(route, 201, state.order);
    }
    if (path === "/v1/orders/current" && req.method() === "GET") {
      return state.order ? reply(route, 200, state.order) : reply(route, 404, { title: "No order in progress", status: 404, code: "no_draft" });
    }
    if (path === "/v1/orders/current" && req.method() === "DELETE") {
      state.order = null;
      return route.fulfill({ status: 204, headers: { ...CORS, "Access-Control-Allow-Origin": req.headers()["origin"] ?? "*" } });
    }
    if (path === "/v1/orders/current" && req.method() === "PATCH" && state.order) {
      const o = state.order as ReturnType<typeof makeOrder>;
      if (body.details) {
        state.details = body.details as Record<string, unknown>;
        const d = body.details as { delivery: { lat: number; lng: number; landmark?: string } };
        state.pin = { lat: d.delivery.lat, lng: d.delivery.lng };
        o.landmark = d.delivery.landmark ?? null;
        state.version += 1;
        requote();
      }
      if (body.vehicle) {
        if (!o.quote.options.some((x) => x.vehicle === body.vehicle)) return reply(route, 422, { title: "Unknown option", status: 422, detail: "that option isn't offered for this order", code: "unknown_option" });
        o.vehicle = String(body.vehicle);
        o.total_kobo = o.quote.options.find((x) => x.vehicle === o.vehicle)!.total_kobo;
      }
      if (body.agent) {
        const pick = AGENTS.find((a) => a.ref === body.agent) ?? AGENTS[0];
        state.agentDistance = pick.delivery_m;
        state.version += 1;
        requote();
        o.agent_preference = body.agent === "best_match" ? { kind: "best_match", ref: AGENTS[0].ref } : { kind: "agent", ref: String(body.agent) };
        o.eta_minutes = 35;
      }
      if (typeof body.agent_note === "string") o.agent_note = body.agent_note || null;
      return reply(route, 200, { ...o, quote_token: body.agent ? "qtok2" : null });
    }
    if (path === "/v1/orders/current/note-voice") {
      state.noteVoice = req.method() === "POST";
      return route.fulfill({ status: 204, headers: { ...CORS, "Access-Control-Allow-Origin": req.headers()["origin"] ?? "*" } });
    }
    if (path === "/v1/orders/current/agents") {
      const vehicle = url.searchParams.get("vehicle") ?? "bicycle";
      const none = far() && vehicle !== "motorbike";
      const list = none ? [] : AGENTS.map(({ delivery_m: _d, ...a }) => a); // eslint-disable-line @typescript-eslint/no-unused-vars
      return reply(route, 200, { vehicle, best_match: list[0] ?? null, agents: list, count: none ? 0 : 6, eta_minutes: none ? null : 35 });
    }
    if (path === "/v1/otp") {
      state.codes += 1;
      return reply(route, 200, { expires_at: new Date(Date.now() + 300_000).toISOString(), resend_after_seconds: 60, phone_last4: "4567" });
    }
    if (path === "/v1/orders/current/checkout" && state.order) {
      state.checkout = body;
      const o = state.order as ReturnType<typeof makeOrder>;
      if (body.code !== "123456") return reply(route, 422, { title: "Code not accepted", status: 422, detail: "That code isn't right.", code: "wrong_code" });
      if (state.expired) {
        state.expired = false;
        state.version += 1;
        requote();
        return reply(route, 409, { title: "Prices were updated", status: 409, detail: "Your quote expired, so we worked out fresh prices. Check the new total.", code: "quote_refreshed", order: { ...o } });
      }
      o.status = "awaiting_payment";
      o.payment_expires_at = new Date(Date.now() + 30 * 60_000).toISOString();
      if (o.agent_note) state.messages.push({ id: "m-note", sender: "customer", kind: "text", body: o.agent_note, media_url: null, duration_ms: null, approval_id: null, masked: false, created_at: new Date().toISOString(), read: false });
      return reply(route, 200, { status: "awaiting_payment", token: "otok", order: o, saved_places: (body.saved_places as unknown[]) ?? [] });
    }
    if (path === "/v1/orders/by-token/otok/tracking") return reply(route, 200, tracking());
    if (path === "/v1/orders/by-token/otok/disputes/options") {
      const o = state.order as ReturnType<typeof makeOrder>;
      const items = o.items.slice(0, 3).map((i, n) => ({ item_id: `it-${n}`, name: i.name, cost_kobo: 250_000 }));
      return reply(route, 200, { stage: state.status === "arrived" && !state.report ? "at_gate" : null, items, credit_available: false, reviewed_now: true, review_from: "07:00" });
    }
    if (path === "/v1/orders/by-token/otok/disputes/media") return reply(route, 201, { media_id: `rp-${state.images++}` });
    if (path === "/v1/orders/by-token/otok/disputes" && req.method() === "POST") {
      const o = state.order as ReturnType<typeof makeOrder>;
      const picked = body.items as Array<{ item_id: string; reason: string }>;
      state.report = {
        id: "dp-1", code: "D-1", stage: "at_gate", status: "open", claimed_kobo: 250_000 * picked.length, refund_kobo: null, refund_to: "card",
        note_to_customer: null, created_at: new Date().toISOString(), decided_at: null,
        items: picked.map((p) => ({ item_id: p.item_id, name: o.items[Number(p.item_id.split("-")[1])].name, reason: p.reason, cost_kobo: 250_000 })),
      };
      state.status = "disputed";
      return reply(route, 201, state.report);
    }
    if (path === "/v1/orders/by-token/otok/disputes/current") {
      if (!state.report) return route.fulfill({ status: 204, headers: { ...CORS, "Access-Control-Allow-Origin": req.headers()["origin"] ?? "*" } });
      return reply(route, 200, state.report);
    }
    if (path === "/v1/orders/by-token/otok/messages" && req.method() === "GET") {
      return reply(route, 200, { messages: state.messages, open: true, unread: state.messages.filter((m) => m.sender !== "customer" && !m.read).length });
    }
    if (path === "/v1/orders/by-token/otok/messages" && req.method() === "POST") {
      const text = String(body.body);
      const masked = /\d{4}\s?\d{3}\s?\d{4}/.test(text);
      const m = { id: String(body.client_id), sender: "customer", kind: "text", body: masked ? text.replace(/0?\d{3,4}\s?\d{3}\s?\d{4}/, "•••") : text, media_url: null, duration_ms: null, approval_id: null, masked, created_at: new Date().toISOString(), read: false };
      state.messages.push(m);
      return reply(route, 201, m);
    }
    if (path === "/v1/orders/by-token/otok/messages/media") {
      const m = { id: url.searchParams.get("client_id"), sender: "customer", kind: url.searchParams.get("kind"), body: null, media_url: "https://media.test/chat/1.jpg", duration_ms: url.searchParams.get("kind") === "voice" ? 8000 : null, approval_id: null, masked: false, created_at: new Date().toISOString(), read: false };
      state.messages.push(m);
      return reply(route, 201, m);
    }
    if (path === "/v1/orders/by-token/otok/messages/read") {
      state.messages.forEach((m) => (m.read = true));
      return route.fulfill({ status: 204, headers: { ...CORS, "Access-Control-Allow-Origin": req.headers()["origin"] ?? "*" } });
    }
    if (path.startsWith("/v1/orders/by-token/otok/approvals/")) {
      state.decided.push(path.split("/").pop()!);
      return reply(route, 200, { status: body.decision === "approve" ? "approved" : "declined" });
    }
    if (path === "/v1/orders/by-token/otok/pay") {
      if (!paystack) return reply(route, 200, { status: "not_live", message: "Payment is not live yet. We'll message you when it is.", url: null });
      state.paymentStarted = true;
      const o = state.order as ReturnType<typeof makeOrder>;
      return reply(route, 200, { status: "checkout", message: "", url: null, reference: "RNP-RN-1001-1-1", access_code: "ac_test", amount_kobo: o.total_kobo, public_key: "pk_test" });
    }
    if (path === "/v1/orders/by-token/otok/payment") {
      const funded = state.status !== "awaiting_payment";
      return reply(route, 200, { status: funded ? "success" : "pending", funded, reference: "RNP-RN-1001-1-1", channel: funded ? "card" : null });
    }
    if (path === "/v1/orders/by-token/otok/refunds") return reply(route, 200, state.refunds);
    if (path === "/v1/public/banks") return reply(route, 200, [{ code: "044", name: "Access Bank" }, { code: "058", name: "GTBank" }]);
    if (path.startsWith("/v1/orders/by-token/otok/refunds/") && path.endsWith("/account")) {
      if (body.account_number !== "0123456789") return reply(route, 422, { title: "Can't use that account", status: 422, detail: "We couldn't find that account. Check the bank and number." });
      state.refundAccount = body;
      return reply(route, 200, { account_name: "ADA OBI", account_last4: "6789" });
    }
    if (path.startsWith("/v1/orders/by-token/otok/refunds/") && path.endsWith("/account/confirm")) {
      const r = state.refunds[0];
      Object.assign(r, { status: "processing", status_text: "On its way", needs_account: false, account_last4: "6789", account_name: "ADA OBI" });
      return reply(route, 200, r);
    }
    if (path === "/v1/orders/by-token/otok") return reply(route, 200, state.order);
    if (path === "/v1/orders/by-token/otok/cancel-preview") {
      const total = (state.order as ReturnType<typeof makeOrder>).total_kobo ?? 0;
      const kind = tracking().cancel_kind;
      const fee = kind === "fee" ? 30_000 : 0;
      return reply(route, 200, { kind, fee_kobo: fee, refund_kobo: kind === "unpaid" ? 0 : total - fee });
    }
    if (path === "/v1/orders/by-token/otok/cancel") {
      state.status = "cancelled";
      return reply(route, 200, state.order);
    }
    return reply(route, 404, { title: "Not mocked", status: 404, detail: path });
  });

  /** Test helpers: what Runns support or Phase 4 would do on the server. */
  return Object.assign(state, {
    /** What Paystack's webhook does on the server: the order is funded. */
    paystackWebhook() {
      state.status = "funded";
    },
    /** Phase 4A: an agent accepts (cancelling now keeps the payment fee). */
    agentAccepts() {
      state.agentAccepted = true;
    },
    /** Phase 4A: the agent is at the gate; the customer sees the delivery PIN. */
    agentArrives() {
      state.status = "arrived";
    },
    /** 4B: Runns upholds the report with the agent at fault; the order completes. */
    reportUpheld() {
      Object.assign(state.report!, { status: "upheld", refund_kobo: state.report!.claimed_kobo, decided_at: new Date().toISOString(), note_to_customer: "Sorry about the fish." });
      state.status = "completed";
    },
    needsAccountRefund() {
      state.refunds.push({ id: "rf-1", reason: "Change from your order", amount_kobo: 29_000, status: "needs_attention", status_text: "We need your account", needs_account: true, account_last4: null, account_name: null, created_at: new Date().toISOString() });
    },
    opsReply(text: string) {
      state.messages.push({ id: `ops-${state.messages.length}`, sender: "ops", kind: "text", body: text, media_url: null, duration_ms: null, approval_id: null, masked: false, created_at: new Date().toISOString(), read: false });
    },
    askApproval() {
      const a = { id: "ap-1", kind: "price_over", item: "Crayfish", delta_kobo: 30_000, expires_at: new Date(Date.now() + 9 * 60_000).toISOString() };
      state.approvals.push(a);
      state.messages.push({ id: "m-ap-1", sender: "system", kind: "approval", body: null, media_url: null, duration_ms: null, approval_id: "ap-1", masked: false, created_at: new Date().toISOString(), read: false });
    },
  });
}
