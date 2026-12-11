import { describe, expect, it } from "vitest";

import { type City, coverageAnswer, coverageKicker } from "@/lib/coverage";

const uyo: City = { slug: "uyo", name: "Uyo", state: "Akwa Ibom", status: "live" };
const ph: City = { slug: "port-harcourt", name: "Port Harcourt", state: "Rivers", status: "soon" };
const calabar: City = { slug: "calabar", name: "Calabar", state: "Cross River", status: "soon" };

describe("coverage copy", () => {
  it("names the live and coming cities from the setting", () => {
    expect(coverageKicker([uyo])).toBe("Now in Uyo");
    expect(coverageKicker([uyo, ph, calabar])).toBe("Now in Uyo · soon in Port Harcourt and Calabar");
    expect(coverageKicker([ph])).toBe("Coming soon to Port Harcourt");
    expect(coverageAnswer([uyo, ph])).toBe("Uyo for now. Coming soon: Port Harcourt. Drop your pin in the app and we confirm straight away.");
  });

  it("names no city when the API is down", () => {
    expect(coverageKicker([])).toBe("Market shopping across Nigeria");
    expect(coverageAnswer([])).toMatch(/^We're opening city by city\./);
  });
});
