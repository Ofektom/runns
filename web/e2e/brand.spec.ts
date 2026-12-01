import { expect, test } from "@playwright/test";

import { mockAuthApi } from "./mock-api";

// Screenshot baselines are Linux ones (CI). Regenerate them with `pnpm test:e2e:snapshots`,
// which runs in the Playwright Docker image; other platforms skip these tests.
test.describe("brand screenshots @screenshot", () => {
  test.skip(process.platform !== "linux", "screenshot baselines are Linux-only");

  test("sign-in shows the wordmark with the accent n", async ({ page }) => {
    await mockAuthApi(page);
    await page.goto("/admin/sign-in");
    await page.evaluate(() => document.fonts.ready);
    await expect(page.getByRole("img", { name: "Runns" })).toBeVisible();
    await expect(page).toHaveScreenshot("sign-in.png", { animations: "disabled", fullPage: true });
  });

  test("admin shell sidebar shows the wordmark with the accent n", async ({ page }) => {
    await mockAuthApi(page, { signedIn: true });
    await page.goto("/admin");
    const sidebar = page.getByRole("complementary");
    await expect(sidebar.getByRole("img", { name: "Runns" })).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    await expect(sidebar).toHaveScreenshot("admin-sidebar.png", { animations: "disabled" });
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
