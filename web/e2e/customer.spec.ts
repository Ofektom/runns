import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { mockCustomerApi } from "./customer-mock";

const UYO = { latitude: 5.0377, longitude: 7.9128 };
const LAGOS = { latitude: 6.45, longitude: 3.39 };

async function noSeriousA11yIssues(page: Page) {
  const results = await new AxeBuilder({ page }).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

async function startAt(page: Page, where: typeof UYO) {
  await page.context().grantPermissions(["geolocation"]);
  await page.context().setGeolocation(where);
  await page.goto("/order");
  await expect(page.getByRole("heading", { name: "Your market “runs”, done for you" })).toBeVisible();
  await page.getByRole("button", { name: "Use my current location" }).click();
}

async function toReview(page: Page) {
  await startAt(page, UYO);
  await expect(page.getByText("We deliver here.")).toBeVisible();
  await page.getByLabel("Landmark or directions").fill("Blue gate");
  await page.getByRole("button", { name: "Next: your list" }).click();

  await expect(page.getByRole("heading", { name: /What should we buy at/ })).toBeVisible();
  await page.getByLabel("Add an item").fill("garri");
  await page.getByRole("button", { name: /Garri, white · paint/ }).click();
  await expect(page.getByText("about ₦3,400")).toBeVisible();
  await page.getByRole("button", { name: "Paste a list" }).click();
  await page.getByLabel("Paste a list").fill("ugwu 1000\nstockfish head 2500");
  await page.getByRole("button", { name: "Add these" }).click();
  await expect(page.getByText("stockfish head", { exact: true })).toBeVisible();
  await expect(page.getByText("₦6,900")).toBeVisible(); // ₦3,400 + ₦1,000 + ₦2,500
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: "Next", exact: true }).click();

  await expect(page.getByRole("heading", { name: "Who should run it?" })).toBeVisible();
  await page.getByRole("radio", { name: /Bicycle/ }).check();
  await expect(page.getByText("Aniekan E.")).toBeVisible();
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: "Next", exact: true }).click();

  await expect(page.getByRole("heading", { name: "Check and pay" })).toBeVisible();
  await page.getByLabel("Name").fill("Ima Udo");
  await page.getByLabel("Phone number").fill("0803 123 4567");
  await page.getByRole("button", { name: "Send code" }).click();
  await expect(page.getByText(/Resend in 0:5\d/)).toBeVisible();
  await page.getByLabel("6-digit code").fill("123456");
  await page.getByRole("checkbox", { name: /I agree to the privacy notice/ }).check();
}

test("web order: start, list, choose, review and SMS code reach awaiting payment", async ({ page }) => {
  test.setTimeout(60_000); // four pages and four accessibility scans
  const api = await mockCustomerApi(page);
  await toReview(page);
  // Total = food ₦6,900 + bicycle fees ₦2,010, as the server priced it.
  await expect(page.getByText("₦8,910").first()).toBeVisible();
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: "Pay ₦8,910" }).click();

  await expect(page).toHaveURL(/\/o\/otok/);
  await expect(page.getByRole("heading", { name: "Waiting for payment" })).toBeVisible();
  await expect(page.getByText("Payment is not live yet. We'll message you when it is.")).toBeVisible();
  expect(api.checkout).toMatchObject({ name: "Ima Udo", code: "123456", consent_version: "2026-12-draft", vehicle: "bicycle" });
  await noSeriousA11yIssues(page);
});

test("a pin outside the delivery area gets a polite decline and can leave a number", async ({ page }) => {
  const api = await mockCustomerApi(page);
  await startAt(page, LAGOS);
  await expect(page.getByText("Sorry, we don't deliver there yet.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Next: your list" })).toBeDisabled();
  await page.getByLabel("Phone number (optional)").fill("0803 123 4567");
  await page.getByRole("checkbox", { name: "Text me when Runns delivers here." }).check();
  await page.getByRole("button", { name: "Tell me when you reach me" }).click();
  await expect(page.getByText("We'll tell you when Runns reaches you.")).toBeVisible();
  expect(api.leads).toBe(1);
  await noSeriousA11yIssues(page);
});

test("an expired quote at checkout shows the fresh total instead of ordering", async ({ page }) => {
  test.setTimeout(60_000);
  await mockCustomerApi(page, { expireQuoteOnce: true });
  await toReview(page);
  await page.getByRole("button", { name: "Pay ₦8,910" }).click();
  await expect(page.getByText("Your quote had expired, so we worked out fresh prices.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Pay ₦8,920" })).toBeVisible();
  await expect(page).toHaveURL(/\/order\/review/);
});

test("the privacy notice and find-my-order pages are accessible", async ({ page }) => {
  await mockCustomerApi(page);
  await page.goto("/privacy");
  await expect(page.getByRole("heading", { name: "Privacy notice" })).toBeVisible();
  await noSeriousA11yIssues(page);
  await page.goto("/order/find");
  await expect(page.getByRole("heading", { name: "Find my order" })).toBeVisible();
  await noSeriousA11yIssues(page);
});

test("the map shows with a pin when tiles load, and the page works without it", async ({ page }) => {
  await mockCustomerApi(page, { mapTiles: "stub" });
  await startAt(page, UYO);
  const map = page.getByRole("application", { name: "Map: tap or drag the pin to your door" });
  await expect(map).toBeVisible();
  await expect(map.locator(".maplibregl-marker")).toBeVisible();
  await expect(page.getByText("We deliver here.")).toBeVisible();
  await noSeriousA11yIssues(page);
});

test("when the map can't load, it hides and the location button still works", async ({ page }) => {
  await mockCustomerApi(page, { mapTiles: "blocked" });
  await startAt(page, UYO);
  await expect(page.getByText("We deliver here.")).toBeVisible();
  await expect(page.getByRole("application", { name: /Map:/ })).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByRole("button", { name: "Next: your list" })).toBeEnabled();
});

test("the home page order box carries the list into the order", async ({ page }) => {
  test.setTimeout(60_000);
  await mockCustomerApi(page);
  await page.route("https://tiles.openfreemap.org/**", (route) => route.abort());
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Your market “runs”, done for you." })).toBeVisible();
  await page.getByLabel("What do you need from the market?").fill("ugwu 1000\nstockfish head 2500");
  await page.getByRole("button", { name: "Get my prices" }).click();
  await expect(page).toHaveURL(/\/order$/, { timeout: 15_000 });
  await page.context().grantPermissions(["geolocation"]);
  await page.context().setGeolocation(UYO);
  await page.getByRole("button", { name: "Use my current location" }).click();
  await page.getByRole("button", { name: "Next: your list" }).click();
  await expect(page.getByText("stockfish head", { exact: true })).toBeVisible();
  await expect(page.getByText("₦3,500")).toBeVisible();
});

test("the home page is accessible", async ({ page }) => {
  await mockCustomerApi(page);
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await noSeriousA11yIssues(page);
});
