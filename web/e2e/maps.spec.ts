import { expect, test, type Page } from "@playwright/test";

import { mockCustomerApi } from "./customer-mock";

// Phase 2.2: the location screen on Google (a stub served at the script URL; Google itself is
// never reached), and the fallback to OpenStreetMap when Google refuses. The build needs
// NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY set (any test value; CI sets one).
test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });
test.setTimeout(90_000);

async function toLocation(page: Page) {
  await page.context().grantPermissions(["geolocation"]);
  await page.context().setGeolocation({ latitude: 5.0377, longitude: 7.9128 });
  await page.goto("/order");
  await page.getByLabel("Type your list").fill("garri 2 paint\nugwu 1000");
  await page.getByRole("button", { name: "Read my list" }).click();
  await page.getByRole("button", { name: "Set delivery location" }).click();
}

type Stub = { tokens: number; autocomplete: Array<{ input: string; token: number; regions: string[]; radius: number }>; fields: string[][]; maps: number };
const stub = (page: Page) => page.evaluate(() => (window as unknown as { __googleStub: Stub }).__googleStub);

test("google: search with a session token, Essentials fields only, the address can be edited and is saved", async ({ page }) => {
  const api = await mockCustomerApi(page, { google: "ok" });
  await toLocation(page);
  await expect(page.locator('[data-map-provider="google"]')).toBeVisible();
  // The pin's address from Geocoding fills the editable field.
  await expect(page.getByLabel(/^Address/)).toHaveValue("12 Stub Street, Uyo");

  await page.getByRole("combobox", { name: "Search street or area" }).fill("ewet");
  await expect(page.getByText("Powered by Google")).toBeVisible();
  await page.getByRole("option", { name: /Google: Ewet Housing Estate/ }).click();
  await expect(page.getByLabel(/^Address/)).toHaveValue("Ewet Housing Estate, Uyo, Akwa Ibom");
  await page.getByLabel(/^Address/).fill("Ewet Housing Estate, Road 3, Uyo");
  await page.getByLabel("Landmark or directions").fill("White gate near the borehole");
  await page.getByRole("button", { name: "Choose your agent" }).click();
  await expect(page).toHaveURL(/\/order\/agent$/);

  const calls = await stub(page);
  expect(calls.maps).toBe(1);
  expect(calls.autocomplete.length).toBeGreaterThan(0);
  expect(calls.autocomplete.every((c) => c.token === 0)).toBe(true); // one session token for the search
  expect(calls.autocomplete[0]).toMatchObject({ regions: ["ng"], radius: 15_000 });
  expect(calls.fields).toEqual([["location", "formattedAddress"]]);
  // Only the customer's confirmed text and the place_id are sent; the pin is the customer's.
  expect(api.details).toMatchObject({
    delivery: { landmark: "White gate near the borehole", address_text: "Ewet Housing Estate, Road 3, Uyo", place_id: "ChIJstub" },
  });
  const skus = api.telemetry.filter((t) => t.kind === "usage").map((t) => t.sku);
  expect(skus).toEqual(expect.arrayContaining(["dynamic_maps", "geocoding", "autocomplete", "place_details"]));
});

test("google refuses (OVER_QUERY_LIMIT): the screen falls back to OpenStreetMap and the fallback is reported", async ({ page }) => {
  const api = await mockCustomerApi(page, { google: "quota" });
  await toLocation(page);
  await expect(page.locator('[data-map-provider="google"]')).toBeVisible();
  await page.getByRole("combobox", { name: "Search street or area" }).fill("ewet");

  await expect(page.locator('[data-map-provider="google"]')).toHaveCount(0);
  await expect(page.getByText(/Google: Ewet/)).toHaveCount(0);
  await expect(page.getByText("Powered by Google")).toHaveCount(0);
  await expect.poll(() => api.telemetry.filter((t) => t.kind === "error")).toEqual([{ kind: "error", screen: "location", reason: "over_query_limit" }]);

  // Our own list works on the fallback.
  await page.getByRole("combobox", { name: "Search street or area" }).fill("oron");
  await page.getByRole("option", { name: /Oron Road/ }).click();
  await page.getByLabel("Landmark or directions").fill("Blue gate by the pharmacy");
  await page.getByRole("button", { name: "Choose your agent" }).click();
  await expect(page).toHaveURL(/\/order\/agent$/);
  expect(api.details).toMatchObject({ delivery: { place_id: null } });
});
