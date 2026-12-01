import { expect, test, type Locator } from "@playwright/test";

import { mockAuthApi } from "./mock-api";

const ACCENT_ON_LIGHT = "rgb(29, 168, 81)"; // #1DA851
const INK = "rgb(23, 32, 27)"; // #17201B

/** Asserts the wordmark's letter colours on the rendered page: ink, with only the second n in the accent. */
async function expectAccentN(wordmark: Locator) {
  const colours = await wordmark
    .locator("span")
    .evaluateAll((letters) => letters.map((el) => getComputedStyle(el).color));
  expect(colours).toEqual([INK, INK, INK, ACCENT_ON_LIGHT, INK]);
}

// The screenshots are attached to the test report for review; the colour checks are the assertion,
// so no OS-specific baseline images are needed.
test.describe("brand on real pages", () => {
  test("sign-in shows the wordmark with the accent n", async ({ page }, testInfo) => {
    await mockAuthApi(page);
    await page.goto("/admin/sign-in");
    const wordmark = page.getByRole("img", { name: "Runns" });
    await expect(wordmark).toBeVisible();
    await expectAccentN(wordmark);
    await page.evaluate(() => document.fonts.ready);
    await testInfo.attach("sign-in", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
  });

  test("admin shell sidebar shows the wordmark with the accent n", async ({ page }, testInfo) => {
    await mockAuthApi(page, { signedIn: true });
    await page.goto("/admin");
    const wordmark = page.getByRole("complementary").getByRole("img", { name: "Runns" });
    await expect(wordmark).toBeVisible();
    await expectAccentN(wordmark);
    await page.evaluate(() => document.fonts.ready);
    await testInfo.attach("admin-shell", { body: await page.screenshot(), contentType: "image/png" });
  });
});

test("app icons are served", async ({ request }) => {
  const manifest = await (await request.get("/manifest.webmanifest")).json();
  expect(manifest.theme_color).toBe("#075E54");
  expect(manifest.background_color).toBe("#075E54");
  const icons = manifest.icons as { src: string; sizes: string; purpose: string }[];
  expect(icons.map((i) => `${i.sizes} ${i.purpose}`)).toEqual(
    expect.arrayContaining(["192x192 any", "512x512 any", "512x512 maskable"]),
  );
  for (const src of [...icons.map((i) => i.src), "/icon.svg", "/apple-icon.png"]) {
    expect((await request.get(src)).ok(), src).toBeTruthy();
  }
});

test("the loader is announced and hidden for its first 300 ms", async ({ page }) => {
  await mockAuthApi(page, { signedIn: true });
  // Hold the session check open so the admin shell keeps showing its loader.
  await page.route("**/v1/admin/auth/refresh", () => new Promise(() => {}));
  await page.goto("/admin");
  const loader = page.getByRole("status", { name: "Loading" });
  await expect(loader).toBeAttached();
  await expect(loader).toHaveCSS("animation-delay", "0.3s");
  await expect(loader).toBeVisible();
});
