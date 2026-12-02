import type { Page, Route } from "@playwright/test";

import { API } from "./mock-api";

/** A small in-memory stand-in for the customer API (shapes from backend/openapi.json). */

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Credentials": "true",
  "Access-Control-Allow-Headers": "content-type, x-requested-with",
  "Access-Control-Allow-Methods": "GET, POST, PATCH, OPTIONS",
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
const OPTIONS = [
  { vehicle: "bicycle", label: "Bicycle", shopping_fee_kobo: 100_000, delivery_fee_kobo: 80_000, service_fee_kobo: 21_000, fees_kobo: 201_000, total_kobo: 0, best: true },
  { vehicle: "walker", label: "Walker", shopping_fee_kobo: 100_000, delivery_fee_kobo: 100_000, service_fee_kobo: 26_000, fees_kobo: 226_000, total_kobo: 0, best: false },
  { vehicle: "motorbike", label: "Motorbike", shopping_fee_kobo: 100_000, delivery_fee_kobo: 100_000, service_fee_kobo: 25_000, fees_kobo: 225_000, total_kobo: 0, best: false },
];

export type MockOptions = { expireQuoteOnce?: boolean; mapTiles?: "blocked" | "stub" };

// A minimal valid map style, so the map can render without reaching OpenFreeMap.
const STUB_STYLE = { version: 8, sources: {}, layers: [{ id: "land", type: "background", paint: { "background-color": "#e8efe9" } }] };

export async function mockCustomerApi(page: Page, { expireQuoteOnce = false, mapTiles = "blocked" }: MockOptions = {}) {
  // Tests never depend on the public tile service: blocked (the page must fall back) or stubbed.
  await page.route("https://tiles.openfreemap.org/**", (route) =>
    mapTiles === "stub"
      ? route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(STUB_STYLE) })
      : route.abort(),
  );
  const state = {
    order: null as null | Record<string, unknown>,
    version: 1,
    expired: expireQuoteOnce,
    codes: 0,
    leads: 0,
    checkout: null as null | Record<string, unknown>,
  };

  const quote = (basket: number, version: number) => ({
    version,
    expires_at: new Date(Date.now() + 30 * 60_000).toISOString(),
    distance_m: 1900,
    blockers: [],
    notes: [],
    options: OPTIONS.map((o) => ({ ...o, service_fee_kobo: o.service_fee_kobo + (version - 1) * 1000, fees_kobo: o.fees_kobo + (version - 1) * 1000, total_kobo: basket + o.fees_kobo + (version - 1) * 1000 })),
  });

  function makeOrder(details: { items: Array<Record<string, unknown>> }, status = "quoted") {
    const items = details.items.map((i) =>
      i.cap_kobo
        ? { name: String(i.text), kind: "A", cap_kobo: i.cap_kobo, quantity_milli: null, unit: null, est_kobo: null }
        : { name: "Garri, white", kind: "B", cap_kobo: null, quantity_milli: i.quantity_milli, unit: "paint", est_kobo: 340_000 * Number(i.quantity_milli) / 1000 },
    );
    const basket = items.reduce((s, i) => s + Number(i.cap_kobo ?? i.est_kobo ?? 0), 0);
    return {
      code: "RN-1001",
      status,
      run_type: "market",
      channel: "web",
      slot: { key: "morning", date: "2026-12-03" },
      landmark: "Blue gate",
      market: "Akpan Andem Market",
      vehicle: null as string | null,
      agent_preference: { kind: "best_match" } as { kind: string; ref?: string },
      basket_kobo: basket,
      total_kobo: null as number | null,
      payment_expires_at: null as string | null,
      is_sample: true,
      items,
      quote: quote(basket, state.version),
      quote_token: "qtok",
    };
  }

  await page.route(`${API}/**`, async (route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: { ...CORS, "Access-Control-Allow-Origin": req.headers()["origin"] ?? "*" } });
    const url = new URL(req.url());
    const path = url.pathname;
    const body = req.postData() ? (req.postDataJSON() as Record<string, unknown>) : {};

    if (path === "/v1/public/config") {
      return reply(route, 200, {
        run_types: [
          { key: "market", name: "Market run", description: "Fresh food and groceries from Itam or Akpan Andem", available: true, form: null },
          { key: "courier", name: "Send a package", description: "Pick up and drop off across Uyo", available: false, form: null },
          { key: "errands", name: "Other errands", description: "Pharmacy, supermarket and more", available: false, form: null },
        ],
        markets: [
          { slug: "akpan-andem", name: "Akpan Andem Market", lat: 5.0285, lng: 7.9225 },
          { slug: "itam", name: "Itam Market", lat: 5.045, lng: 7.901 },
        ],
        slots: [{ key: "morning", label: "Tomorrow morning", deliver_by: "13:00", date: "2026-12-03" }],
        next_day_cutoff: "21:00",
        same_day_enabled: false,
        min_basket_kobo: 500_000,
        max_items: 40,
        voice_enabled: false,
        voice_max_seconds: 120,
        otp_resend_seconds: 60,
        privacy_version: "2026-12-draft",
        features: { order_live_purchases: false, order_chat: false, order_live_map: false },
      });
    }
    if (path === "/v1/locations/resolve") {
      const inZone = Number(body.lat) < 5.5;
      return reply(route, 200, inZone
        ? { in_zone: true, nearest: "akpan-andem", markets: [{ slug: "akpan-andem", name: "Akpan Andem Market", distance_m: 1900 }, { slug: "itam", name: "Itam Market", distance_m: 2600 }] }
        : { in_zone: false, markets: [], nearest: null });
    }
    if (path === "/v1/leads") {
      state.leads += 1;
      return reply(route, 201, { saved: true });
    }
    if (path === "/v1/catalog/items") {
      return reply(route, 200, { items: [{ id: GARRI, slug: "garri-white", name: "Garri, white", unit: "paint", category: "staples", price_kobo: 310_000, is_sample: true }] });
    }
    if (path === "/v1/catalog/estimate") {
      const items = body.items as Array<{ item_id: string; quantity_milli: number }>;
      return reply(route, 200, items.map((i) => ({ item_id: i.item_id, unit_price_kobo: 310_000, est_kobo: Math.round((310_000 * i.quantity_milli * 1.1) / 1000 / 10_000) * 10_000 })));
    }
    if (path === "/v1/parse/text") {
      return reply(route, 200, {
        status: "done",
        token: null,
        rows: [
          { line: "ugwu 1000", name: "Ugwu", matched: true, item_id: "00000000-0000-0000-0000-00000000000b", slug: "ugwu", quantity_milli: null, unit: "bunch", cap_kobo: 100_000, unit_price_kobo: 50_000, est_kobo: null, is_sample: true, reason: null },
          { line: "stockfish head 2500", name: "stockfish head", matched: false, item_id: null, slug: null, quantity_milli: null, unit: null, cap_kobo: 250_000, unit_price_kobo: null, est_kobo: null, is_sample: false, reason: null },
        ],
      });
    }
    if (path === "/v1/orders" && req.method() === "POST") {
      state.order = makeOrder(body.details as { items: Array<Record<string, unknown>> });
      return reply(route, 201, state.order);
    }
    if (path === "/v1/orders/current" && req.method() === "GET") {
      return state.order ? reply(route, 200, state.order) : reply(route, 404, { title: "No order in progress", status: 404, code: "no_draft" });
    }
    if (path === "/v1/orders/current" && req.method() === "PATCH" && state.order) {
      const o = state.order as ReturnType<typeof makeOrder>;
      if (body.vehicle) {
        o.vehicle = String(body.vehicle);
        o.total_kobo = o.quote.options.find((x) => x.vehicle === o.vehicle)!.total_kobo;
      }
      if (body.agent) o.agent_preference = body.agent === "best_match" ? { kind: "best_match" } : { kind: "agent", ref: String(body.agent) };
      return reply(route, 200, o);
    }
    if (path === "/v1/orders/current/agents") {
      return reply(route, 200, [
        { ref: "sample-aniekan", first_name: "Aniekan E.", initials: "AE", rating_tenths: 49, completed_runs: 212, distance_m: 1200, badge: "Gold", is_sample: true },
        { ref: "sample-idara", first_name: "Idara U.", initials: "IU", rating_tenths: 48, completed_runs: 96, distance_m: 2000, badge: null, is_sample: true },
      ]);
    }
    if (path === "/v1/otp") {
      state.codes += 1;
      return reply(route, 200, { expires_at: new Date(Date.now() + 300_000).toISOString(), resend_after_seconds: 60, phone_last4: "4567" });
    }
    if (path === "/v1/orders/current/checkout" && state.order) {
      state.checkout = body;
      const o = state.order as ReturnType<typeof makeOrder>;
      if (body.code !== "123456") return reply(route, 422, { title: "Code not accepted", status: 422, detail: "That code isn't right.", code: "wrong_code", attempts_left: 4 });
      if (state.expired) {
        state.expired = false;
        state.version = 2;
        const refreshed = { ...o, quote: quote(o.basket_kobo, 2) };
        refreshed.total_kobo = refreshed.quote.options.find((x) => x.vehicle === o.vehicle)!.total_kobo;
        state.order = refreshed;
        return reply(route, 409, { title: "Prices were updated", status: 409, detail: "Your quote expired, so we worked out fresh prices. Check the new total.", code: "quote_refreshed", order: refreshed });
      }
      o.status = "awaiting_payment";
      o.payment_expires_at = new Date(Date.now() + 30 * 60_000).toISOString();
      return reply(route, 200, { status: "awaiting_payment", token: "otok", order: o });
    }
    if (path === "/v1/orders/by-token/otok/pay") {
      return reply(route, 200, { status: "not_live", message: "Payment is not live yet. We'll message you when it is.", url: null });
    }
    if (path === "/v1/orders/by-token/otok") return reply(route, 200, state.order);
    if (path === "/v1/orders/by-token/otok/cancel") {
      (state.order as Record<string, unknown>).status = "cancelled";
      return reply(route, 200, state.order);
    }
    return reply(route, 404, { title: "Not mocked", status: 404, detail: path });
  });
  return state;
}
