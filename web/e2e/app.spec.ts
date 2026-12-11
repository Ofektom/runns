import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { join } from "node:path";

import { FAR_LAT, mockCustomerApi } from "./customer-mock";

// The customer app on a phone-sized screen (Phase 2.1). Screenshots go to the report.
test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });
test.setTimeout(90_000);

const UYO = { latitude: 5.0377, longitude: 7.9128 };
const FAR = { latitude: FAR_LAT + 0.002, longitude: 7.975 };
const FIXTURES = join(__dirname, "fixtures");

async function noSeriousA11yIssues(page: Page) {
  const results = await new AxeBuilder({ page }).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

async function shot(page: Page, info: TestInfo, name: string) {
  await info.attach(name, { body: await page.screenshot(), contentType: "image/png" });
}

async function startAt(page: Page, where = UYO) {
  await page.context().grantPermissions(["geolocation"]);
  await page.context().setGeolocation(where);
  await page.goto("/order");
  await expect(page.getByRole("heading", { level: 1, name: "Your market runs, done for you" })).toBeVisible();
}

/** List (attach a photo) → items → delivery spot → nearest agents. */
async function toAgents(page: Page, info?: TestInfo) {
  const googleRequests: string[] = [];
  page.on("request", (r) => {
    if (/googleapis\.com|maps\.google/.test(r.url())) googleRequests.push(r.url());
  });
  await startAt(page);
  await expect(page.getByText("Ewet Housing Estate")).toBeVisible();
  await expect(page.getByRole("button", { name: "Pepper" })).toBeVisible();
  if (info) await shot(page, info, "1-list");
  await page.getByLabel("Attach a photo or PDF of your list").setInputFiles(join(FIXTURES, "list.jpg"));

  await expect(page).toHaveURL(/\/order\/items$/);
  await expect(page.getByText(/We read 4 items/)).toBeVisible();
  await expect(page.getByText("from your photo", { exact: false })).toBeVisible();
  await expect(page.getByText("We can't price this one yet. Set the most you want to spend.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Set delivery location" })).toBeDisabled();
  await page.getByLabel("Most to spend on stockfish head").fill("2500");
  await page.getByRole("button", { name: "Note for agent" }).click();
  await page.getByRole("textbox", { name: "Note for your agent" }).fill("Buy the tomatoes from Mama Ekaette");
  await page.getByRole("button", { name: "Save note" }).click();
  if (info) await shot(page, info, "2-items");
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: "Set delivery location" }).click();

  await expect(page).toHaveURL(/\/order\/location$/);
  await expect(page.getByText(/6 sample agents near this spot · nearest 0\.6 km away/)).toBeVisible();
  // Searching moves the pin; the result can be tapped (it isn't hidden behind the sheet).
  await page.getByRole("combobox", { name: "Search street or area" }).fill("oron");
  await page.getByRole("option", { name: /Oron Road/ }).click();
  await expect(page.getByRole("option", { name: /Oron Road/ })).toHaveCount(0);
  await page.getByLabel("Landmark or directions").fill("Blue gate, opposite the pharmacy");
  // maps.provider = osm (the default): nothing from Google is loaded.
  expect(googleRequests).toEqual([]);
  await expect(page.locator("#google-maps-js")).toHaveCount(0);
  // Real-time is the default; booking ahead is the option.
  await expect(page.getByRole("radio", { name: "As soon as possible" })).toBeChecked();
  await expect(page.getByText(/coming soon/i)).toHaveCount(0);
  // Later-today slots sit under Today with ASAP; Book ahead holds future dates only.
  await expect(page.getByRole("radio", { name: "This evening" })).toBeVisible();
  await page.getByRole("tab", { name: "Book ahead" }).click();
  await expect(page.getByRole("radio", { name: "Tomorrow morning" })).toBeVisible();
  await expect(page.getByRole("radio", { name: "This evening" })).toHaveCount(0);
  await page.getByRole("tab", { name: "Today" }).click();
  await page.getByRole("radio", { name: "As soon as possible" }).click();
  if (info) await shot(page, info, "3-location");
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: "Choose your agent" }).click();

  await expect(page).toHaveURL(/\/order\/agent$/);
  await expect(page.getByRole("heading", { name: "6 sample agents near you" })).toBeVisible();
  await expect(page.getByText("These are sample agents for testing.", { exact: false })).toBeVisible();
}

test("the whole order: photo list, note, delivery spot, agent, confirm, tracking and chat", async ({ page }, info) => {
  const api = await mockCustomerApi(page);
  await toAgents(page, info);
  await expect(page.getByText("~35 min to you")).toBeVisible();
  await expect(page.locator("body")).not.toContainText(/Itam|Akpan/); // customers never see a market
  await shot(page, info, "4-agent");
  await noSeriousA11yIssues(page);

  // A closer agent's market means a lower delivery fee.
  await page.getByRole("radio", { name: /Idara U\./ }).click();
  await page.getByRole("button", { name: "Review and pay" }).click();
  const farther = await page.getByRole("button", { name: /^Pay ₦/ }).textContent();
  await page.keyboard.press("Escape");
  await page.getByRole("radio", { name: /Aniekan E\./ }).click();
  await page.getByRole("button", { name: "Review and pay" }).click();
  const closer = await page.getByRole("button", { name: /^Pay ₦/ }).textContent();
  const naira = (s: string | null) => Number((s ?? "").replace(/\D/g, ""));
  expect(naira(closer)).toBeLessThan(naira(farther));

  // Confirm sheet: summary, breakdown, held safe, phone, a pasted 6-digit code, Pay.
  await expect(page.getByRole("heading", { name: "Confirm your order" })).toBeVisible();
  await expect(page.getByText(/Your money is held safe/)).toBeVisible();
  await page.getByRole("button", { name: /Details/ }).click();
  await expect(page.getByRole("dialog").getByText("Shopping budget")).toBeVisible();
  await page.getByLabel("Your phone number").fill("803 412 7781");
  await page.getByRole("button", { name: "Send code by SMS" }).click();
  await expect(page.getByRole("button", { name: /Resend in 0:5\d/ })).toBeVisible();
  await page.getByLabel("6-digit code sent by SMS").fill("123456");
  await shot(page, info, "5-confirm");
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: /^Pay ₦/ }).click();

  // Tracking: payment isn't live yet (Phase 3).
  await expect(page).toHaveURL(/\/o\/otok$/, { timeout: 20_000 });
  await expect(page.getByRole("heading", { name: "Payment not live yet" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("button", { name: "Call agent" })).toBeDisabled();
  expect(api.checkout).toMatchObject({ code: "123456", vehicle: "walker" }); // the cheapest option is preselected
  await shot(page, info, "6-tracking-unpaid");
  await noSeriousA11yIssues(page);

  // Finding an agent, then shopping with an approval to answer.
  api.status = "funded";
  await page.reload();
  await expect(page.getByRole("heading", { name: "Finding your agent" })).toBeVisible();
  api.status = "shopping";
  api.askApproval();
  await page.reload();
  await expect(page.getByText("Live · Shopping · 3 of 4")).toBeVisible();
  await expect(page.getByText("Crayfish is ₦300 over")).toBeVisible();
  await expect(page.getByRole("link", { name: "Call agent" })).toBeVisible();
  await shot(page, info, "7-tracking-shopping");
  await page.getByRole("button", { name: "Items 3/4" }).click();
  await expect(page.getByRole("dialog", { name: "Your items" })).toBeVisible();
  await page.keyboard.press("Escape");

  // Chat: the note opens it; send, receive from Runns support, approve inline, send a photo.
  await page.getByRole("link", { name: /Chat/ }).click();
  await expect(page).toHaveURL(/\/o\/otok\/chat$/);
  await expect(page.getByText("Buy the tomatoes from Mama Ekaette")).toBeVisible();
  await page.getByLabel("Message Aniekan").fill("Call me on 0803 412 7781");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("Call me on •••")).toBeVisible();
  api.opsReply("Hi from Runns support");
  await page.reload();
  await expect(page.getByText("Hi from Runns support")).toBeVisible();
  await page.getByRole("button", { name: "Approve +₦300" }).click();
  await expect.poll(() => api.decided).toEqual(["ap-1"]);
  await page.getByLabel("Photo to send").setInputFiles(join(FIXTURES, "list.jpg"));
  await expect(page.getByRole("img", { name: "Photo in the chat" })).toBeVisible();
  await shot(page, info, "8-chat");
  await noSeriousA11yIssues(page);
});

test("a PDF list is read and Back keeps everything", async ({ page }) => {
  await mockCustomerApi(page);
  await startAt(page);
  await page.getByLabel("Attach a photo or PDF of your list").setInputFiles(join(FIXTURES, "list.pdf"));
  await expect(page.getByText("from your file", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page).toHaveURL(/\/order$/);
  await page.getByRole("button", { name: /Back to your 4 items/ }).click();
  await expect(page.getByText(/We read 4 items/)).toBeVisible();
  await page.reload(); // the draft survives a reload
  await expect(page.getByText(/We read 4 items/)).toBeVisible();
});

test("scan: the gallery photo is read; an unclear photo asks to retake or type", async ({ page }, info) => {
  await mockCustomerApi(page, { readUnclear: true });
  await startAt(page);
  await page.getByRole("link", { name: "Scan list" }).click();
  await expect(page.getByRole("heading", { name: "Scan your list" })).toBeVisible();
  await page.getByLabel("Photo from gallery").setInputFiles(join(FIXTURES, "list.jpg"));
  await expect(page.getByText(/We couldn't read this clearly/)).toBeVisible();
  await shot(page, info, "1b-scan-unclear");
  await page.getByRole("button", { name: "Type instead" }).click();
  await expect(page).toHaveURL(/\/order/);
  await expect(page.getByLabel("Type your list")).toBeFocused();
});

test("typed list, then a far pin: the vehicle switch and the empty-area fallback", async ({ page }, info) => {
  const api = await mockCustomerApi(page);
  await startAt(page);
  await page.getByLabel("Type your list").fill("garri 2 paint\nugwu 1000\ntomatoes 2000");
  await page.getByRole("button", { name: "Read my list" }).click();
  await expect(page.getByText(/We read 3 items/)).toBeVisible();
  await page.getByRole("button", { name: "Set delivery location" }).click();
  // A landmark is required before choosing an agent.
  await expect(page.getByRole("button", { name: "Choose your agent" })).toBeDisabled();
  await page.getByLabel("Landmark or directions").fill("gate");
  await expect(page.getByRole("button", { name: "Choose your agent" })).toBeDisabled();
  await page.getByLabel("Landmark or directions").fill("Green gate by the school");
  await page.getByRole("button", { name: "Choose your agent" }).click();
  await page.getByRole("radio", { name: /Bicycle/ }).click();

  // Move the pin far away: bicycles aren't offered there, so the app offers the next vehicle.
  await page.getByRole("button", { name: "Back" }).click();
  await page.context().setGeolocation(FAR);
  await page.getByRole("button", { name: "Use my location" }).click();
  await expect(page.getByText("No agent near this spot yet").or(page.getByText(/2 sample agents near this spot/))).toBeVisible();
  await page.getByRole("button", { name: "Choose your agent" }).click();
  await expect(page.getByRole("heading", { name: "Bicycle isn't available for this spot" })).toBeVisible();
  await shot(page, info, "vehicle-switch");
  await page.getByRole("button", { name: "Use walker" }).click();

  await expect(page.getByRole("heading", { name: "No agent near you yet" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Review and pay" })).toBeDisabled();
  await page.getByLabel("Text me when an agent is near").fill("0803 123 4567");
  await page.getByRole("button", { name: "Notify me" }).click();
  await expect(page.getByText(/We'll text you when an agent is near you/)).toBeVisible();
  expect(api.leads.at(-1)).toMatchObject({ reason: "no_agent", consent: true });
  await shot(page, info, "empty-area");
  await noSeriousA11yIssues(page);
});

test("an expired quote at checkout shows the fresh total instead of ordering", async ({ page }) => {
  await mockCustomerApi(page, { expireQuoteOnce: true });
  await toAgents(page);
  await page.getByRole("button", { name: "Review and pay" }).click();
  const before = await page.getByRole("button", { name: /^Pay ₦/ }).textContent();
  await page.getByLabel("Your phone number").fill("803 412 7781");
  await page.getByRole("button", { name: "Send code by SMS" }).click();
  await page.getByLabel("6-digit code sent by SMS").fill("123456");
  await page.getByRole("button", { name: /^Pay ₦/ }).click();
  await expect(page.getByRole("dialog").getByText(/fresh prices/)).toBeVisible();
  await expect(page.getByRole("button", { name: /^Pay ₦/ })).not.toHaveText(before ?? "");
  await expect(page).toHaveURL(/\/order\/agent/);
});

test("the app keeps to a 430 px column on wide screens and shows no site chrome", async ({ page }) => {
  await mockCustomerApi(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/order");
  const box = await page.locator("[data-app-frame]").boundingBox();
  expect(box?.width).toBeLessThanOrEqual(430);
  await expect(page.getByRole("link", { name: "Open the app" })).toHaveCount(0);
  await expect(page.locator("footer")).toHaveCount(0);
});

test("your list: Uyo units, a quantity we can't price, edit and add items with a confirm, cancel the note", async ({ page }) => {
  await mockCustomerApi(page);
  await startAt(page);
  await page.getByLabel("Type your list").fill("garri 10 cups\nrice 2 mudu");
  await page.getByRole("button", { name: "Read my list" }).click();
  await expect(page).toHaveURL(/\/order\/items$/);

  // Garri by the cup is priced by the cup; the unit can be switched, never converted.
  await expect(page.getByLabel("Unit for Garri, white")).toHaveValue("cup");
  await expect(page.getByLabel("How many Garri, white")).toHaveValue("10");
  await expect(page.getByText("≈ ₦3,300").first()).toBeVisible();
  await page.getByLabel("Unit for Garri, white").selectOption("custard bucket");
  await expect(page.getByText("≈ ₦34,100").first()).toBeVisible();
  await page.getByLabel("Unit for Garri, white").selectOption("cup");
  await expect(page.getByText("≈ ₦3,300").first()).toBeVisible();

  // Uyo sells rice by the cup: "2 mudu" stays a quantity in the customer's unit and asks for a spend.
  const rice = page.getByRole("radiogroup", { name: "How to buy Rice, foreign" });
  await expect(rice.getByRole("radio", { name: "Quantity" })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByLabel("How many Rice, foreign")).toHaveValue("2");
  await expect(page.getByLabel("Unit for Rice, foreign")).toHaveValue("mudu");
  await expect(page.getByText("We can't price this one yet. Set the most you want to spend.")).toBeVisible();
  await page.getByLabel("Most to spend on Rice, foreign").fill("6000");

  // Edit: rename, then Save; the card comes back as an ordinary card with its amounts.
  await page.getByRole("button", { name: "Edit Rice, foreign" }).click();
  await page.getByLabel("Item name").fill("Rice, local");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByLabel("Item name")).toHaveCount(0);
  await expect(page.getByLabel("Most to spend on Rice, local")).toHaveValue("₦6,000");
  await expect(page.getByLabel("Unit for Rice, local")).toHaveValue("mudu");

  // Add: "Garri", 3 custard, then Add to list. It joins the price list's Garri, white by the custard bucket.
  await page.getByRole("button", { name: "Delete Garri, white" }).click();
  await page.getByRole("button", { name: "Add an item" }).click();
  await page.getByLabel("Item name").fill("Garri");
  await expect(page.getByRole("button", { name: "Garri, white" })).toBeVisible();
  await page.getByRole("radiogroup", { name: "How to buy Garri" }).getByRole("radio", { name: "Quantity" }).click();
  await page.getByLabel("How many Garri").fill("3");
  await page.getByLabel("Unit for Garri").fill("custard");
  await page.getByRole("button", { name: "Add to list" }).click();
  await expect(page.getByLabel("Item name")).toHaveCount(0);
  await expect(page.getByLabel("Unit for Garri, white")).toHaveValue("custard bucket");
  await expect(page.getByLabel("How many Garri, white")).toHaveValue("3");
  await expect(page.getByText("≈ ₦10,200").first()).toBeVisible();

  // A typed item not in the price list: Spend up to, then Add to list. It gets the same toggle.
  await page.getByRole("button", { name: "Add an item" }).click();
  await page.getByLabel("Item name").fill("palm oil");
  await page.getByLabel("Most to spend on palm oil").fill("2000");
  await page.getByRole("button", { name: "Add to list" }).click();
  await expect(page.getByRole("radiogroup", { name: "How to buy palm oil" })).toBeVisible();

  await expect(page.getByText("Shopping budget · 3 items")).toBeVisible();
  await expect(page.getByText("≈ ₦18,200")).toBeVisible();
  await expect(page.getByRole("button", { name: "Set delivery location" })).toBeEnabled();

  // The note sheet has a visible Cancel, not only swipe-down.
  await page.getByRole("button", { name: "Note for agent" }).click();
  await page.getByRole("textbox", { name: "Note for your agent" }).fill("not this");
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("textbox", { name: "Note for your agent" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Note for agent" })).toBeVisible();
});

test("an unfinished order: continue where you stopped, start a new one, or clear the list", async ({ page }) => {
  await mockCustomerApi(page);
  await startAt(page);
  await page.getByLabel("Type your list").fill("garri 2 paint\nugwu 1000\ntomatoes 2000");
  await page.getByRole("button", { name: "Read my list" }).click();
  await expect(page.getByText(/We read \d+ items/)).toBeVisible();

  // Opening the app again offers the unfinished order.
  await page.goto("/order");
  const card = page.getByRole("region", { name: "Your unfinished order" });
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Continue where I stopped" }).click();
  // The list was read and the spot came from the device, but the order wasn't saved yet:
  // continue on the delivery-spot step.
  await expect(page).toHaveURL(/\/order\/location$/);

  await page.goto("/order");
  await card.getByRole("button", { name: "Start a new order" }).click();
  await card.getByRole("button", { name: "Discard it?" }).click();
  await expect(card).toHaveCount(0);
  await expect(page.getByLabel("Type your list")).toHaveValue("");

  // Clear list empties the list in one go (two taps).
  await page.getByLabel("Type your list").fill("rice 5000");
  await page.getByRole("button", { name: "Clear list" }).click();
  await page.getByRole("button", { name: "Clear the whole list?" }).click();
  await expect(page.getByLabel("Type your list")).toHaveValue("");
});

test("reduced motion: steps change without animation and the list still reads", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mockCustomerApi(page);
  await startAt(page);
  await page.getByLabel("Type your list").fill("garri 2 paint\nugwu 1000\ntomatoes 2000");
  await page.getByRole("button", { name: "Read my list" }).click();
  await expect(page.getByText(/We read 3 items/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.classList.contains("app-fade"))).toBe(false);
});

test("the map falls back to the self-hosted Uyo style when OpenFreeMap is down", async ({ page }) => {
  test.skip(!process.env.NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL?.startsWith("https://map.test"), "needs the fallback style URL at build time");
  await mockCustomerApi(page, { mapTiles: "fallback" });
  await startAt(page);
  await page.goto("/order/location");
  await expect(page.locator("[data-map-style]")).toHaveAttribute("data-map-style", /map\.test/, { timeout: 30_000 });
});

test("Home and Office: set one from the pin, then pick it from the saved-places popup", async ({ page }, info) => {
  await mockCustomerApi(page);
  await startAt(page);
  await page.getByLabel("Type your list").fill("garri 2 paint\nugwu 1000\ntomatoes 2000");
  await page.getByRole("button", { name: "Read my list" }).click();
  await page.getByRole("button", { name: "Set delivery location" }).click();

  await page.getByLabel("Landmark or directions").fill("Presbyterian Church, Wellington Bassey Way");
  await page.getByRole("button", { name: "Set Home" }).click();
  await expect(page.getByRole("heading", { name: "Save this spot as Home?" })).toBeVisible();
  await page.getByRole("button", { name: "Save as Home" }).click();
  await expect(page.getByRole("button", { name: /Home · Ewet Housing Estate/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Update Home to this spot" })).toBeVisible();

  // The next order: the popup offers the saved place, or another address.
  await page.evaluate(() => window.localStorage.removeItem("runns.draft.v2"));
  await page.goto("/order");
  await page.getByLabel("Type your list").fill("garri 2 paint\nugwu 1000\ntomatoes 2000");
  await page.getByRole("button", { name: "Read my list" }).click();
  await page.getByRole("button", { name: "Set delivery location" }).click();
  await expect(page.getByRole("heading", { name: "Deliver to a saved place?" })).toBeVisible();
  await shot(page, info, "saved-places-popup");
  await page.getByRole("button", { name: /^Home Ewet Housing Estate/ }).click();
  await expect(page.getByLabel("Landmark or directions")).toHaveValue("Presbyterian Church, Wellington Bassey Way");
  await noSeriousA11yIssues(page);
});

test("pay with Paystack: the popup, Confirming your payment, then held safe; a refund asks for an account", async ({ page }, info) => {
  const api = await mockCustomerApi(page, { paystack: true });
  await toAgents(page);
  await page.getByRole("button", { name: "Review and pay" }).click();
  await page.getByLabel("Your phone number").fill("803 412 7781");
  await page.getByRole("button", { name: "Send code by SMS" }).click();
  await page.getByLabel("6-digit code sent by SMS").fill("123456");
  await page.getByRole("button", { name: /^Pay ₦/ }).click();

  await expect(page).toHaveURL(/\/o\/otok$/, { timeout: 20_000 });
  await expect(page.getByRole("heading", { name: "Waiting for payment" })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: /^Pay ₦/ }).click();
  // The popup closed after paying, but only the webhook funds the order.
  await expect(page.getByText("Confirming your payment…")).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { __paystackCodes?: string[] }).__paystackCodes)).toEqual(["ac_test"]);
  await shot(page, info, "9-confirming");
  await page.waitForTimeout(3_500);
  await expect(page.getByText("Confirming your payment…")).toBeVisible();
  api.paystackWebhook();
  await expect(page.getByRole("heading", { name: "Finding your agent" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Your money is held safe until you confirm delivery.")).toBeVisible();
  await noSeriousA11yIssues(page);

  // A refund the bank couldn't send back automatically: the customer gives an account.
  api.needsAccountRefund();
  await page.reload();
  await expect(page.getByText("₦290 refund")).toBeVisible();
  await expect(page.getByText("We need your account")).toBeVisible();
  await page.getByLabel("Your bank").selectOption("044");
  await page.getByLabel("Account number").fill("0123456789");
  await page.getByRole("button", { name: "Check account" }).click();
  await expect(page.getByText(/Send ₦290 to ADA OBI · account ending 6789\?/)).toBeVisible();
  await shot(page, info, "10-refund-account");
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: "Yes, send it" }).click();
  await expect(page.getByText("On its way")).toBeVisible();
  expect(api.refundAccount).toMatchObject({ bank_code: "044", account_number: "0123456789" });
  await expect(page.locator("body")).not.toContainText(/escrow/i);
});

test("after paying: cancel shows the fee once an agent accepts, and the PIN shows when the agent arrives", async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const api = await mockCustomerApi(page, { paystack: true });
  await toAgents(page);
  await page.getByRole("button", { name: "Review and pay" }).click();
  await page.getByLabel("Your phone number").fill("803 412 7781");
  await page.getByRole("button", { name: "Send code by SMS" }).click();
  await page.getByLabel("6-digit code sent by SMS").fill("123456");
  await page.getByRole("button", { name: /^Pay ₦/ }).click();
  await expect(page).toHaveURL(/\/o\/otok$/, { timeout: 20_000 });
  api.paystackWebhook();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Finding your agent" })).toBeVisible({ timeout: 15_000 });

  // Before an agent accepts, cancelling refunds everything.
  await page.getByRole("button", { name: "Cancel this order" }).click();
  await expect(page.getByText(/We refund all ₦/)).toBeVisible();
  await page.getByRole("button", { name: "Keep order" }).click();

  // Once one accepts, the payment fee is kept, and the sheet says so before confirming.
  api.agentAccepts();
  await page.getByRole("button", { name: "Cancel this order" }).click();
  await expect(page.getByText(/We keep ₦300 for the payment fee and refund ₦/)).toBeVisible();
  await shot(page, info, "11-cancel-fee");
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: "Keep order" }).click();

  // At the gate: the customer sees the 4-digit PIN to give after checking the items.
  api.agentArrives();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Aniekan has arrived" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByLabel("Delivery PIN 4 8 2 1")).toBeVisible();
  await expect(page.getByRole("button", { name: "Cancel this order" })).toHaveCount(0);
  await shot(page, info, "12-delivery-pin");
  await noSeriousA11yIssues(page);

  // 4B: something is wrong, so the customer reports it at the gate instead of giving the PIN.
  await page.getByRole("link", { name: "Something wrong? Report it now" }).click();
  await expect(page.getByRole("heading", { name: "Report a problem" })).toBeVisible();
  const first = page.getByRole("checkbox").first();
  await first.check();
  await page.getByRole("radio", { name: "Wrong item" }).click();
  await expect(page.getByRole("button", { name: "Send report" })).toBeDisabled(); // a photo is needed
  await page.getByLabel("Photo of the problem").setInputFiles({ name: "fish.jpg", mimeType: "image/jpeg", buffer: Buffer.from("/9j/4AAQSkZJRgABAQ", "base64") });
  await expect(page.getByText("Photo 1")).toBeVisible();
  await expect(page.getByText(/you get back up to ₦2,500/)).toBeVisible();
  await shot(page, info, "13-report");
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: "Send report" }).click();
  await expect(page).toHaveURL(/\/o\/otok$/);
  await expect(page.getByText(/Problem reported · We're looking at it/)).toBeVisible({ timeout: 15_000 });
  expect(api.report?.items).toEqual([expect.objectContaining({ reason: "wrong_item" })]);

  // Runns upholds it: the refund is on its way.
  api.reportUpheld();
  await page.reload();
  await expect(page.getByText(/Problem reported · Refund approved/)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("₦2,500 is on its way back to you.")).toBeVisible();
  await shot(page, info, "14-report-decided");
  await expect(page.locator("body")).not.toContainText(/escrow/i);
});
