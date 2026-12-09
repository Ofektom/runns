import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { FEES, mockCustomerApi } from "./customer-mock";

const PAGES = [
  ["/", "Your market runs, done for you"],
  ["/how-it-works", "Four steps from list to gate"],
  ["/become-an-agent", "Know the market? Earn with Runns"],
  ["/pricing", "Simple fees, shown before you pay"],
  ["/help", "Questions, answered"],
] as const;

test.describe("website on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  for (const [path, title] of PAGES) {
    test(`${path} renders, links to the app and names no market`, async ({ page }, info) => {
      await mockCustomerApi(page);
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
      await expect(page.getByRole("link", { name: "Open the app" })).toHaveAttribute("href", "/order");
      await expect(page.getByRole("link", { name: "WhatsApp" }).first()).toBeVisible();
      await expect(page.locator("footer")).toContainText("Runns is part of the Kopkad Suite by Kopkad Technology Systems Ltd");
      for (const cta of await page.getByRole("link", { name: "Start an order" }).all()) {
        await expect(cta).toHaveAttribute("href", "/order");
      }
      await expect(page.locator("body")).not.toContainText(/Itam|Akpan|escrow/i);
      const results = await new AxeBuilder({ page }).analyze();
      expect(results.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
      await info.attach(`site${path.replace(/\//g, "-") || "-home"}`, { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
    });
  }

  test("the pricing page shows exactly the seeded fee bands", async ({ page }) => {
    await mockCustomerApi(page);
    await page.goto("/pricing");
    const shopping = page.getByTestId("shopping-bands");
    for (const band of FEES.shopping) {
      await expect(shopping).toContainText(band.label);
      await expect(shopping).toContainText(`₦${(band.amount_kobo / 100).toLocaleString("en-NG")}`);
    }
    const delivery = page.getByTestId("delivery-bands");
    for (const vehicle of ["bicycle", "motorbike"]) {
      for (const band of FEES.delivery[vehicle]) {
        await expect(delivery).toContainText(band.label);
        await expect(delivery).toContainText(`₦${(band.amount_kobo / 100).toLocaleString("en-NG")}`);
      }
    }
    await expect(page.getByText(/Fees may change before launch/)).toBeVisible();
  });

  test("the menu opens as a sheet and closes with Escape", async ({ page }) => {
    await page.goto("/help");
    await page.getByRole("button", { name: "Menu" }).click();
    await expect(page.getByRole("dialog", { name: "Menu" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog", { name: "Menu" })).toHaveCount(0);
  });
});

test("desktop home uses the wide landing layout", async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "You set the price. Not the trader." })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Send market runs to family in Uyo" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Market day without the market stress." })).toBeVisible();
  await info.attach("site-home-desktop", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
});
