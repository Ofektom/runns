import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { CostCard, OptionCard } from "@/components/order/parts";
import { BoughtSoFar, DeliveryPin, MessageAgent, NeedsYourOk, YourMoney } from "@/components/order/phase4";
import type { Order } from "@/lib/api/types";
import { DEFAULT_MAP_STYLE, mapStyleUrl } from "@/lib/map";
import { formatKm, formatNaira, formatQuantity, parseNairaInput } from "@/lib/money";
import { basketKobo, toDetails, type Draft, type DraftItem } from "@/lib/order/draft";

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

  it("builds the market intake", () => {
    const draft: Draft = {
      runType: "market",
      delivery: { lat: 5.03, lng: 7.91, landmark: "Blue gate" },
      market: "itam",
      slot: "morning",
      items: [item({}), item({ itemId: null, unitPriceKobo: null, mode: "spend", capKobo: 220_000, text: "stockfish head" })],
    };
    expect(toDetails(draft)).toEqual({
      market: "itam",
      delivery: { lat: 5.03, lng: 7.91, landmark: "Blue gate" },
      slot: "morning",
      items: [
        { text: "garri 2 paint", item_id: item({}).itemId, unit: "paint", cap_kobo: null, quantity_milli: 2000 },
        { text: "stockfish head", item_id: null, unit: "paint", cap_kobo: 220_000, quantity_milli: null },
      ],
    });
  });
});

const ORDER: Order = {
  code: "RN-1001",
  status: "quoted",
  run_type: "market",
  channel: "web",
  slot: { key: "morning", date: "2026-12-03" },
  landmark: "Blue gate",
  market: "Itam Market",
  vehicle: "bicycle",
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
    for (const line of ["Food budget", "₦13,300", "Shopping (6 items)", "₦1,500", "Delivery (bicycle, 2.6 km)", "₦800", "Service fee", "₦190", "Total", "₦15,790"]) {
      expect(text).toContain(line);
    }
  });

  it("marks the best option", () => {
    const html = renderToStaticMarkup(<OptionCard option={ORDER.quote!.options[0]} selected onSelect={() => {}} />);
    expect(html).toContain("Best for this list");
    expect(html).toContain("₦2,490");
  });
});

describe("Phase 4 order-page cards render from fixtures", () => {
  it("needs your OK", () => {
    const html = renderToStaticMarkup(
      <NeedsYourOk approval={{ item: "Crayfish", detail: "2 mudu", amountKobo: 290_000, overKobo: 30_000, reason: "Prices went up this week." }} minutes={10} />,
    );
    expect(html).toContain("Approve +₦300");
    expect(html).toContain("No answer in 10 minutes");
  });

  it("bought so far, your money, chat and the PIN", () => {
    expect(renderToStaticMarkup(<BoughtSoFar purchases={[{ item: "Ugwu", amountKobo: 100_000, note: "Within budget" }]} />)).toContain("₦1,000");
    const money = renderToStaticMarkup(<YourMoney money={{ paidKobo: 1_579_000, releasedKobo: 615_000 }} />);
    expect(money).toContain("₦9,640");
    const chat = renderToStaticMarkup(<MessageAgent agent="Aniekan" messages={[{ from: "you", text: "Hot pepper please", at: "9:33", seen: true }]} />);
    expect(chat).toContain("never sees your phone number");
    expect(renderToStaticMarkup(<DeliveryPin pin="4821" />)).toContain("4821");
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
