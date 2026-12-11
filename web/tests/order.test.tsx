import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { shouldDismiss } from "@/components/app/bottom-sheet";
import { minutesLeft } from "@/components/app/screens/tracking-screen";
import { CostCard, OptionCard } from "@/components/order/parts";
import type { Order } from "@/lib/api/types";
import { transitionKind } from "@/lib/app/transitions";
import { DEFAULT_MAP_STYLE, fallbackStyleUrl, mapStyleUrl, mapStyles } from "@/lib/map";
import { formatKm, formatNaira, formatQuantity, parseNairaInput } from "@/lib/money";
import {
  DRAFT_KEY,
  EMPTY_DRAFT,
  basketKobo,
  clearDraft,
  draftTouched,
  describeQuantity,
  fromPastItem,
  fromRow,
  getDraft,
  hasProgress,
  needsSpend,
  parseDraft,
  resetDraftCache,
  resumePath,
  setDraft,
  toDetails,
  type Draft,
  type DraftItem,
} from "@/lib/order/draft";

describe("money", () => {
  it.each([
    [0, "₦0"],
    [123_450, "₦1,234"],
    [99_999_900, "₦999,999"],
    [-30_000, "-₦300"],
    [null, "₦0"],
  ])("formatNaira(%s) = %s", (kobo, text) => {
    expect(formatNaira(kobo)).toBe(text);
  });

  it.each([
    ["1500", 150_000],
    ["₦1,500", 150_000],
    [" 2 000 ", 200_000],
    ["1.5k", null],
    ["", null],
    ["0", null],
  ])("parseNairaInput(%s) = %s", (text, kobo) => {
    expect(parseNairaInput(text)).toBe(kobo);
  });

  it("formats quantities and distances", () => {
    expect(formatQuantity(2_000)).toBe("2");
    expect(formatQuantity(500)).toBe("0.5");
    expect(formatKm(2_600)).toBe("2.6 km");
  });
});

const item = (over: Partial<DraftItem>): DraftItem => ({
  key: "k",
  text: "garri 2 paint",
  name: "Garri, white",
  itemId: "11111111-1111-1111-1111-111111111111",
  unit: "paint",
  unitPriceKobo: 310_000,
  mode: "quantity",
  capKobo: null,
  quantity: 2,
  estKobo: 680_000,
  isSample: true,
  ...over,
});

describe("draft", () => {
  it("totals caps and server estimates", () => {
    expect(basketKobo([item({}), item({ mode: "spend", capKobo: 100_000 }), item({ estKobo: null })])).toBe(780_000);
  });

  it("builds the order details, never with a market", () => {
    const draft: Draft = {
      ...EMPTY_DRAFT,
      delivery: { lat: 5.03, lng: 7.91, landmark: "Blue gate", label: "Ewet Housing Estate", address_text: "4a Akpabio Street, Uyo", place_id: "ChIJtest" },
      slot: "morning",
      items: [item({}), item({ itemId: null, unitPriceKobo: null, mode: "spend", capKobo: 220_000, text: "stockfish head" })],
    };
    const details = toDetails(draft);
    expect(details).not.toHaveProperty("market");
    expect(details).toEqual({
      delivery: { lat: 5.03, lng: 7.91, landmark: "Blue gate", address_text: "4a Akpabio Street, Uyo", place_id: "ChIJtest" },
      buy_from: null, // no named place: any agent nearby shops where it's best (4B §3.17)
      slot: "morning",
      items: [
        { text: "garri 2 paint", item_id: item({}).itemId, unit: "paint", cap_kobo: null, quantity_milli: 2000 },
        { text: "stockfish head", item_id: null, unit: "paint", cap_kobo: 220_000, quantity_milli: null },
      ],
    });
  });

  it("keeps a quantity the price list can't price, and asks for the most to spend", () => {
    // Uyo sells rice by the cup: "rice 2 mudu" needs a spend, and keeps its 2 mudu (never converted).
    const mudu = fromRow({
      line: "rice 2 mudu", name: "Rice, foreign", matched: false, item_id: null, slug: null, quantity_milli: 2000,
      unit: "mudu", units: [], cap_kobo: null, unit_price_kobo: null, est_kobo: null, is_sample: false, reason: "unit_mismatch",
    });
    // It stays a quantity, in the customer's unit, and asks for the most to spend.
    expect(mudu).toMatchObject({ mode: "quantity", itemId: null, quantity: 2, unit: "mudu", capKobo: null });
    expect(needsSpend(mudu)).toBe(true);
    const capped = { ...mudu, capKobo: 600_000 };
    expect(needsSpend(capped)).toBe(false);
    expect(basketKobo([capped])).toBe(600_000);
    const details = toDetails({ ...EMPTY_DRAFT, items: [capped, item({ mode: "spend", capKobo: 100_000, howMuch: "5 cups" })] });
    expect(details.items).toMatchObject([
      { text: "Rice, foreign (2 mudu)", item_id: null, unit: "mudu", cap_kobo: 600_000, quantity_milli: null },
      { text: "Garri, white (5 cups)", cap_kobo: 100_000, quantity_milli: null },
    ]);
    // A quantity item, and a draft saved before howMuch existed, send their text as before.
    expect(toDetails({ ...EMPTY_DRAFT, items: [item({}), item({ mode: "spend", capKobo: 1 })] }).items).toMatchObject([{ text: "garri 2 paint" }, { text: "garri 2 paint" }]);
    expect([describeQuantity(1000, "bunch"), describeQuantity(3000, "bunch"), describeQuantity(2000, "cup"), describeQuantity(2500, null), describeQuantity(null, "cup")]).toEqual([
      "1 bunch",
      "3 bunches",
      "2 cups",
      "2.5",
      "",
    ]);
  });

  it("prices garri by the cup when the customer wrote cups, with the item's other units to switch to", () => {
    const cups = fromRow({
      line: "garri 10 cups", name: "Garri, white", matched: true, item_id: "item-1", slug: "garri-white", quantity_milli: 10_000,
      unit: "cup", cap_kobo: null, unit_price_kobo: 30_000, est_kobo: 330_000, is_sample: true, reason: null,
      units: [{ name: "custard bucket", price_kobo: 310_000 }, { name: "cup", price_kobo: 30_000 }],
    });
    expect(cups).toMatchObject({ mode: "quantity", unit: "cup", quantity: 10, estKobo: 330_000, howMuch: "" });
    expect(cups.units).toEqual([{ name: "custard bucket", priceKobo: 310_000 }, { name: "cup", priceKobo: 30_000 }]);
    expect(toDetails({ ...EMPTY_DRAFT, items: [cups] }).items).toEqual([
      { text: "garri 10 cups", item_id: "item-1", unit: "cup", cap_kobo: null, quantity_milli: 10_000 },
    ]);
  });

  it("turns a past order's lines into a new draft, priced afresh", () => {
    const quantity = fromPastItem({ text: "garri 2 paint", name: "Garri", item_id: "item-1", unit: "paint", cap_kobo: null, quantity_milli: 2000 });
    expect(quantity).toMatchObject({ mode: "quantity", itemId: "item-1", quantity: 2, capKobo: null, estKobo: null, isSample: false });
    expect(needsSpend(quantity)).toBe(true); // until the items step fetches a fresh estimate
    const spend = fromPastItem({ text: "stockfish head", name: "Stockfish head", item_id: null, unit: null, cap_kobo: 220_000, quantity_milli: null });
    expect(spend).toMatchObject({ mode: "spend", capKobo: 220_000, quantity: 1 });
    expect(needsSpend(spend)).toBe(false);
    expect(quantity.key).not.toBe(spend.key);
  });

  it("knows an unfinished order and where to continue it", () => {
    expect(hasProgress(EMPTY_DRAFT)).toBe(false);
    expect(hasProgress({ ...EMPTY_DRAFT, listText: "  " })).toBe(false);
    expect(hasProgress({ ...EMPTY_DRAFT, listText: "garri" })).toBe(true);
    const spot = { lat: 5.03, lng: 7.91, landmark: "Blue gate", label: null };
    expect(resumePath({ ...EMPTY_DRAFT, listText: "garri" }, false)).toBe("/order");
    expect(resumePath({ ...EMPTY_DRAFT, items: [item({})] }, false)).toBe("/order/items");
    expect(resumePath({ ...EMPTY_DRAFT, items: [item({})], delivery: spot }, false)).toBe("/order/location");
    expect(resumePath({ ...EMPTY_DRAFT, items: [item({})], delivery: spot }, true)).toBe("/order/agent");
  });

  it("tells a fresh app open from a change made since", () => {
    resetDraftCache();
    expect(draftTouched()).toBe(false);
    setDraft({ listText: "garri" });
    expect(draftTouched()).toBe(true);
    clearDraft();
    resetDraftCache();
    expect(draftTouched()).toBe(false);
  });
});

const ORDER: Order = {
  code: "RN-1001",
  status: "quoted",
  run_type: "market",
  channel: "web",
  slot: { key: "morning", date: "2026-12-03" },
  landmark: "Blue gate",
  vehicle: "bicycle",
  has_voice_note: false,
  agent_preference: { kind: "best_match" },
  basket_kobo: 1_330_000,
  total_kobo: 1_579_000,
  payment_expires_at: null,
  is_sample: true,
  items: Array.from({ length: 6 }, (_, i) => ({ name: `Item ${i}`, kind: "A", cap_kobo: 100_000, quantity_milli: null, unit: null, est_kobo: null })),
  quote: {
    version: 1,
    expires_at: "2026-12-03T10:00:00Z",
    distance_m: 2_600,
    blockers: [],
    notes: [],
    options: [
      { vehicle: "bicycle", label: "Bicycle", shopping_fee_kobo: 150_000, delivery_fee_kobo: 80_000, service_fee_kobo: 19_000, fees_kobo: 249_000, total_kobo: 1_579_000, best: true },
    ],
  },
};

describe("cost card and options", () => {
  it("matches the review wireframe's breakdown", () => {
    const text = renderToStaticMarkup(<CostCard order={ORDER} option={ORDER.quote!.options[0]} />).replace(/<[^>]+>/g, "|");
    for (const line of ["Shopping budget", "₦13,300", "Shopping (6 items)", "₦1,500", "Delivery (bicycle, 2.6 km)", "₦800", "Service fee", "₦190", "Total", "₦15,790"]) {
      expect(text).toContain(line);
    }
  });

  it("marks the best option", () => {
    const html = renderToStaticMarkup(<OptionCard option={ORDER.quote!.options[0]} selected onSelect={() => {}} />);
    expect(html).toContain("Best for this list");
    expect(html).toContain("₦2,490");
  });
});

describe("draft storage", () => {
  class MemoryStorage {
    data = new Map<string, string>();
    full = false;
    getItem(k: string) {
      return this.data.get(k) ?? null;
    }
    setItem(k: string, v: string) {
      if (this.full) throw new DOMException("full", "QuotaExceededError");
      this.data.set(k, v);
    }
    removeItem(k: string) {
      this.data.delete(k);
    }
  }

  function withStorage(local: MemoryStorage | "blocked", session = new MemoryStorage()) {
    const win: Record<string, unknown> = {};
    Object.defineProperty(win, "localStorage", {
      get() {
        if (local === "blocked") throw new DOMException("denied", "SecurityError");
        return local;
      },
    });
    win.sessionStorage = session;
    (globalThis as { window?: unknown }).window = win;
    resetDraftCache();
    return session;
  }

  it("keeps the draft in localStorage and survives a reload", () => {
    const local = new MemoryStorage();
    withStorage(local);
    setDraft({ listText: "garri 2 paint" });
    expect(JSON.parse(local.getItem(DRAFT_KEY)!).listText).toBe("garri 2 paint");
    resetDraftCache(); // a reload
    expect(getDraft().listText).toBe("garri 2 paint");
    clearDraft();
    expect(local.getItem(DRAFT_KEY)).toBeNull();
  });

  it("falls back to sessionStorage when localStorage is blocked or full", () => {
    const session = withStorage("blocked");
    setDraft({ listText: "ugwu 1000" });
    expect(JSON.parse(session.getItem(DRAFT_KEY)!).listText).toBe("ugwu 1000");
    const full = new MemoryStorage();
    full.full = true;
    const session2 = withStorage(full);
    setDraft({ listText: "tomatoes" });
    expect(JSON.parse(session2.getItem(DRAFT_KEY)!).listText).toBe("tomatoes");
  });

  it("drops corrupt or old drafts", () => {
    expect(parseDraft("{not json")).toEqual(EMPTY_DRAFT);
    expect(parseDraft(JSON.stringify({ v: 1, market: "itam" }))).toEqual(EMPTY_DRAFT);
    expect(parseDraft(JSON.stringify({ v: 2, listText: "x", items: "nope" })).items).toEqual([]);
  });

  it("flags items that still need a spend", () => {
    expect(needsSpend(item({ mode: "spend", capKobo: null, itemId: null }))).toBe(true);
    expect(needsSpend(item({ mode: "spend", capKobo: 100_000 }))).toBe(false);
    expect(needsSpend(item({}))).toBe(false);
  });
});

describe("app shell helpers", () => {
  it("swipe-down closes a sheet after a quarter of its height or a quick flick", () => {
    expect(shouldDismiss(60, 400, 400)).toBe(false); // short and slow
    expect(shouldDismiss(101, 400, 400)).toBe(true); // past a quarter
    expect(shouldDismiss(30, 40, 400)).toBe(true); // a flick
    expect(shouldDismiss(-50, 40, 400)).toBe(false); // upwards
    expect(shouldDismiss(81, 2000, 200)).toBe(true); // at least 80 px on small sheets
  });

  it("uses View Transitions where available, a fade otherwise, nothing under reduced motion", () => {
    const media = (reduce: boolean) => ({ matchMedia: () => ({ matches: reduce }) });
    (globalThis as { window?: unknown }).window = media(false);
    expect(transitionKind({ startViewTransition: () => undefined } as unknown as Document)).toBe("view-transition");
    expect(transitionKind({} as Document)).toBe("fade");
    (globalThis as { window?: unknown }).window = media(true);
    expect(transitionKind({ startViewTransition: () => undefined } as unknown as Document)).toBe("none");
  });

  it("shows the approval countdown", () => {
    const now = Date.parse("2026-12-03T10:00:00Z");
    expect(minutesLeft("2026-12-03T10:09:41Z", now)).toBe("9:41");
    expect(minutesLeft("2026-12-03T09:00:00Z", now)).toBe("0:00");
  });
});

describe("map style", () => {
  it.each([
    [undefined, DEFAULT_MAP_STYLE],
    ["", DEFAULT_MAP_STYLE],
    ["off", null],
    ["OFF", null],
    ["https://tiles.example.com/style.json", "https://tiles.example.com/style.json"],
    ["http://tiles.example.com/style.json", null],
    ["http://localhost:8080/style.json", "http://localhost:8080/style.json"],
    ["not a url", null],
  ])("mapStyleUrl(%s) = %s", (raw, expected) => {
    expect(mapStyleUrl(raw)).toBe(expected);
  });

  it("defaults to OpenFreeMap (free, no key, commercial use allowed)", () => {
    expect(DEFAULT_MAP_STYLE).toBe("https://tiles.openfreemap.org/styles/liberty");
  });

  it("fails over to the self-hosted Uyo style", () => {
    expect(fallbackStyleUrl(undefined)).toBeNull();
    expect(fallbackStyleUrl("https://map.example.com/uyo/style.json")).toBe("https://map.example.com/uyo/style.json");
    expect(fallbackStyleUrl("http://map.example.com/style.json")).toBeNull();
    expect(fallbackStyleUrl("/map/uyo/style.json")).toBe("/map/uyo/style.json");
    expect(mapStyles()).toEqual([DEFAULT_MAP_STYLE]);
  });
});

describe("vendored MapLibre worker", () => {
  it("is an unmodified copy of the installed package's worker", async () => {
    const { readFileSync } = await import("node:fs");
    const { join } = await import("node:path");
    const root = join(__dirname, "..");
    const served = readFileSync(join(root, "public/vendor/maplibre/maplibre-gl-worker.mjs"));
    const installed = readFileSync(join(root, "node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs"));
    expect(served.equals(installed)).toBe(true);
  });
});
