import { describe, expect, it } from "vitest";

import { purchaseSummary, suggestedQuantityMilli } from "@/lib/agent/purchase";

describe("buy sheet helpers", () => {
  it("prefills what the limit buys at the index price", () => {
    expect(suggestedQuantityMilli({ quantity_milli: null, unit_price_kobo: 60_000, limit_kobo: 300_000 })).toBe(5_000);
    expect(suggestedQuantityMilli({ quantity_milli: 2_000, unit_price_kobo: 60_000, limit_kobo: 300_000 })).toBe(2_000);
    expect(suggestedQuantityMilli({ quantity_milli: null, unit_price_kobo: null, limit_kobo: 300_000 })).toBeNull();
  });
  it("reads the purchase back, so a swapped price and quantity shows", () => {
    expect(purchaseSummary("Rice", 300_000, 5_000, "cup")).toBe("Rice · 5 cups · ₦3,000 · ₦600 a cup");
    expect(purchaseSummary("Rice", 500, 3_000_000, "cup")).toBe("Rice · 3,000 cups · ₦5 · under ₦1 a cup");
    expect(purchaseSummary("Pepper", 150_000, null, null)).toBe("Pepper · ₦1,500");
  });
});
