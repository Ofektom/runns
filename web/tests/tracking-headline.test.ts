import { describe, expect, it } from "vitest";

import { headline } from "@/components/app/screens/tracking-screen";

const agent = { first_name: "Ofofonono", initials: "OO", rating_tenths: 0, vehicle: "walker" };
const flags = { unpaid: false, finding: false };

describe("order card headline", () => {
  it("follows the order's stage, never 'shopping' after delivery (RN-1009)", () => {
    expect(headline({ status: "shopping", label: "Shopping", agent }, flags)).toBe("Ofofonono is shopping");
    expect(headline({ status: "out_for_delivery", label: "On the way", agent }, flags)).toBe("Ofofonono is on the way");
    expect(headline({ status: "arrived", label: "Arrived", agent }, flags)).toBe("Ofofonono has arrived");
    expect(headline({ status: "completed", label: "Delivered", agent }, flags)).toBe("Ofofonono delivered your order");
    expect(headline({ status: "funded", label: "Paid", agent: null }, { unpaid: false, finding: true })).toBe("Finding your agent");
    // Bought, waiting for the agent's Start delivery (decision 10).
    expect(headline({ status: "shopping", label: "Shopping", agent, start_by: "2026-12-10T11:00:00Z" }, flags)).toBe("Your items are bought");
  });
});
