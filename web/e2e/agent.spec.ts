import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route, type TestInfo } from "@playwright/test";

import { API, mockAuthApi } from "./mock-api";

// Phase 4A: the agent app (join, home, offer, shop, deliver, wallet) and the admin review.

const UYO = { latitude: 5.0333, longitude: 7.9266 };
const ORDER = "0193c0de-0000-7000-8000-0000000000aa";
const AGENT = "0193c0de-0000-7000-8000-0000000000bb";
const PHOTO = Buffer.from("/9j/4AAQSkZJRgABAQ", "base64");

const reply = (route: Route, status: number, body?: unknown) =>
  route.fulfill({
    status,
    headers: {
      "Access-Control-Allow-Origin": route.request().headers()["origin"] ?? "*",
      "Access-Control-Allow-Credentials": "true",
      "Content-Type": status >= 400 ? "application/problem+json" : "application/json",
    },
    body: body === undefined ? "" : JSON.stringify(body),
  });

async function noSeriousA11yIssues(page: Page) {
  const results = await new AxeBuilder({ page }).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

async function shot(page: Page, info: TestInfo, name: string) {
  await info.attach(name, { body: await page.screenshot(), contentType: "image/png" });
}

type Item = { id: string; name: string; quantity_milli: number | null; unit: string | null; limit_kobo: number; auto_ok_kobo: number; state: string; paid_kobo: number | null };

async function mockAgentApi(page: Page, { status = "active" as string, signedIn = true } = {}) {
  const me = {
    id: AGENT,
    status,
    display_name: "Idara U.",
    first_name: status === "active" ? "Idara" : null,
    last_name: status === "active" ? "Udo" : null,
    transport_mode: status === "active" ? "bicycle" : null,
    tier: "T0",
    online: false,
    phone_last4: "4567",
    nin_last4: null as string | null,
    bank_name: null as string | null,
    account_last4: null as string | null,
    account_name: null as string | null,
    bank_name_matches: null as boolean | null,
    bank_fix_reason: null,
    reject_reason: null,
    guarantor_confirmed: false,
    step: 1,
    steps_done: { move: status === "active", id: status === "active", bank: status === "active", guarantor: status === "active" },
  };
  const items: Item[] = [
    { id: "i-garri", name: "Garri", quantity_milli: 2000, unit: "cups", limit_kobo: 300_000, auto_ok_kobo: 15_000, state: "waiting", paid_kobo: null },
    { id: "i-crayfish", name: "Crayfish", quantity_milli: 2000, unit: "cups", limit_kobo: 240_000, auto_ok_kobo: 12_000, state: "waiting", paid_kobo: null },
  ];
  const state = {
    session: signedIn,
    offerOpen: false,
    orderStatus: "agent_assigned",
    approvals: [] as Array<{ id: string; kind: string; item_id: string; delta_kobo: number; status: string; expires_at: string | null }>,
    released: 0,
    proven: 0,
    pinTries: 3,
    posts: [] as string[],
    consented: false,
    items,
    // 4B split orders: the hand-off the order view carries (null on an unsplit order).
    handoff: null as null | Record<string, unknown>,
    canHandOff: false,
    disputeId: null as string | null,
    dispute: {
      id: "dp-1", code: "D-1", order_id: ORDER, order_code: "RN-2046", stage: "at_gate", status: "open", role: "shopper",
      items: [{ name: "Crayfish", reason: "wrong_item", cost_kobo: 270_000, purchase_photo_urls: ["https://media.test/buy/cray.jpg"] }],
      customer_photo_urls: ["https://media.test/dispute/1.jpg"], customer_note: "This is prawns, not crayfish",
      reply_due_at: new Date(Date.now() + 30 * 60_000).toISOString(), can_reply: true, my_reply: null as string | null,
      created_at: new Date().toISOString(),
    } as Record<string, unknown>,
  };
  const order = () => ({
    id: ORDER,
    code: "RN-2046",
    status: state.orderStatus,
    vehicle: "bicycle",
    customer_first_name: "Ada",
    note: "Big tomatoes, please",
    note_voice_url: null,
    items,
    items_left: items.filter((i) => i.state !== "bought" && i.state !== "skipped").length,
    approvals: state.approvals,
    money: { released_kobo: state.released, proven_kobo: state.proven, next_tranche_kobo: state.released ? 240_000 : null, prove_more_kobo: Math.max(0, 270_000 - state.proven), bank_last4: "6789" },
    delivery: { landmark: "Blue gate opposite the pharmacy", address_text: "Road 3, Ewet Housing", lat: 5.03, lng: 7.92, distance_m: 400, eta_minutes: 2 },
    arrived_at: state.orderStatus === "arrived" ? new Date().toISOString() : null,
    can_call: true,
    chat_open: true,
    unread: 0,
    pin_locked: false,
    pin_attempts_left: state.orderStatus === "arrived" ? state.pinTries : null,
    handoff: state.handoff,
    can_hand_off: state.canHandOff,
    dispute_id: state.disputeId,
  });
  const token = () => ({ access_token: "agent-access", token_type: "bearer", expires_in: 900, agent: me });

  await page.route(`${API}/v1/agent/**`, async (route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return reply(route, 204);
    const path = new URL(req.url()).pathname.replace("/v1/agent", "");
    const body = (() => {
      try {
        return (req.postDataJSON() ?? {}) as Record<string, unknown>;
      } catch {
        return {};
      }
    })();
    if (req.method() !== "GET") state.posts.push(path);
    if (path === "/auth/refresh") return state.session ? reply(route, 200, token()) : reply(route, 401, { title: "Signed out", status: 401 });
    if (path === "/auth/otp") return reply(route, 200, { phone_last4: "4567", expires_in: 600 });
    if (path === "/auth/verify") {
      if (!body.consent && !state.consented) return reply(route, 422, { title: "Consent needed", status: 422, detail: "Please agree to the privacy notice.", code: "consent_required" });
      state.consented = true;
      state.session = true;
      return reply(route, 200, token());
    }
    if (path === "/me") return reply(route, 200, me);
    if (path === "/onboarding/move") {
      Object.assign(me, { first_name: body.first_name, last_name: body.last_name, transport_mode: body.transport_mode });
      me.steps_done.move = true;
      return reply(route, 200, me);
    }
    if (path.startsWith("/onboarding/media/")) return reply(route, 201, { media_id: `m-${path.split("/").pop()}` });
    if (path === "/onboarding/id") {
      me.nin_last4 = String(body.nin).slice(-4);
      me.steps_done.id = true;
      return reply(route, 200, me);
    }
    if (path === "/onboarding/bank") {
      Object.assign(me, { bank_name: body.bank_name, account_last4: String(body.account_number).slice(-4), account_name: "IDARA UDO", bank_name_matches: true });
      me.steps_done.bank = true;
      return reply(route, 200, { account_name: "IDARA UDO", matches: true, agent: me });
    }
    if (path === "/onboarding/guarantor") {
      me.steps_done.guarantor = true;
      return reply(route, 200, me);
    }
    if (path === "/onboarding/submit") {
      me.status = "in_review";
      return reply(route, 200, me);
    }
    if (path === "/push-key") return reply(route, 200, { enabled: false, public_key: null });
    if (path === "/online") {
      me.online = Boolean(body.online);
      state.offerOpen = me.online;
      return reply(route, 200, { online: me.online, next_seconds: 30 });
    }
    if (path === "/presence") return reply(route, 200, { online: me.online, next_seconds: 30 });
    if (path === "/home") {
      const current = state.orderStatus !== "agent_assigned" || state.posts.includes(`/offers/of-1/accept`)
        ? { order_id: ORDER, code: "RN-2046", status: state.orderStatus, action: "add_item", released_kobo: state.released, proven_kobo: state.proven }
        : null;
      return reply(route, 200, {
        first_name: me.first_name, vehicle: "bicycle", tier: "T0", online: me.online, earned_today_kobo: 144_500, week_orders: 3, week_earned_kobo: 501_900,
        rating_tenths: 48, completed_orders: 12, next_tier: "T1", next_tier_orders: 20, current: state.orderStatus === "completed" ? null : current, recent: [],
      });
    }
    if (path === "/offers/current") {
      if (!state.offerOpen) return reply(route, 204);
      return reply(route, 200, {
        id: "of-1", code: "RN-2046", earn_kobo: 144_500, budget_kobo: 540_000, item_count: 2, area: "Ewet Housing", near: "Itam market", distance_m: 2100,
        vehicle: "bicycle", deliver: "now", slot_key: "now", note: "Big tomatoes, please", note_voice_url: null, seconds_left: 90,
        expires_at: new Date(Date.now() + 90_000).toISOString(),
      });
    }
    if (path === "/offers/of-1/accept") {
      state.offerOpen = false;
      return reply(route, 200, { order_id: ORDER, code: "RN-2046" });
    }
    if (path === `/orders/${ORDER}`) return reply(route, 200, order());
    if (path.startsWith(`/orders/${ORDER}/media/`)) return reply(route, 201, { media_id: "m-photo" });
    if (path === `/orders/${ORDER}/check-in`) {
      state.orderStatus = "shopping";
      state.released = 270_000;
      return reply(route, 200, { first_tranche_kobo: 270_000, bank_last4: "6789", order: order() });
    }
    if (path === `/orders/${ORDER}/purchases`) {
      const item = items.find((i) => i.id === body.item_id)!;
      Object.assign(item, { state: "bought", paid_kobo: body.price_kobo });
      state.proven += Number(body.price_kobo);
      return reply(route, 201, { released_next: false, order: order() });
    }
    if (path === `/orders/${ORDER}/approvals`) {
      const a = { id: "ap-1", kind: "price_over", item_id: String(body.item_id), delta_kobo: Number(body.delta_kobo), status: "approved", expires_at: null };
      state.approvals.push(a); // the customer approves at once in this mock
      items.find((i) => i.id === body.item_id)!.state = "approved";
      return reply(route, 201, a);
    }
    if (path === `/orders/${ORDER}/done-shopping`) {
      state.orderStatus = "out_for_delivery";
      return reply(route, 200, order());
    }
    if (path === `/orders/${ORDER}/hand-off`) {
      state.canHandOff = false;
      state.handoff = {
        role: "shopper", stage: "finding_rider", meeting_label: "Itam Junction · nearest to you", meeting_lat: 5.045, meeting_lng: 7.901, code: "5173",
        code_attempts_left: null, code_locked: false, rider: null, shopper_first_name: null, pickup_issue: null,
      };
      return reply(route, 200, order());
    }
    if (path === `/orders/${ORDER}/pickup`) {
      if (body.code !== "5173") return reply(route, 422, { title: "Wrong code", status: 422, detail: "That code is wrong.", code: "wrong_code", attempts_left: 4 });
      state.orderStatus = "out_for_delivery";
      state.handoff = { ...state.handoff, stage: "handed_off" };
      return reply(route, 200, order());
    }
    if (path === `/orders/${ORDER}/arrive`) {
      state.orderStatus = "arrived";
      return reply(route, 200, order());
    }
    if (path === `/orders/${ORDER}/complete`) {
      if (body.pin !== "4821") {
        state.pinTries -= 1;
        return reply(route, 422, { title: "Wrong PIN", status: 422, detail: "That PIN is wrong.", code: "wrong_pin", attempts_left: state.pinTries });
      }
      state.orderStatus = "completed";
      return reply(route, 200, order());
    }
    if (path === "/disputes/dp-1") return reply(route, 200, state.dispute);
    if (path === "/disputes/dp-1/reply") {
      Object.assign(state.dispute, { my_reply: String(body.text), can_reply: false });
      return reply(route, 200, state.dispute);
    }
    if (path === "/wallet") {
      return reply(route, 200, { available_kobo: 144_500, goods_money_kobo: 0, reserve_kobo: 0, bank_name: "Access Bank", account_last4: "6789", payout_time: "18:00", payouts: [] });
    }
    if (path === "/wallet/transactions") {
      return reply(route, 200, { items: [{ id: "t1", kind: "agent_fees", memo: "RN-2046", order_id: ORDER, amount_kobo: 144_500, at: new Date().toISOString() }], next_cursor: null });
    }
    if (path === "/withdrawals") return reply(route, 200, { gross_kobo: 144_500, reserve_kobo: 0, fee_kobo: 1_000, net_kobo: 143_500, status: "preview" });
    return reply(route, 404, { title: "Not mocked", status: 404, detail: path });
  });
  await page.route(`${API}/v1/public/banks`, (route) => reply(route, 200, [{ code: "044", name: "Access Bank" }]));
  return state;
}

async function atUyo(page: Page) {
  await page.context().grantPermissions(["geolocation"]);
  await page.context().setGeolocation(UYO);
  await page.setViewportSize({ width: 390, height: 844 });
}

test("a new agent signs in by SMS code, agrees to the privacy notice, and joins in four steps", async ({ page }, info) => {
  test.setTimeout(90_000);
  await atUyo(page);
  const api = await mockAgentApi(page, { status: "applicant", signedIn: false });
  await page.goto("/agent");
  await page.getByLabel("Phone number").fill("0803 123 4567");
  await page.getByRole("button", { name: "Send code" }).click();
  await expect(page.getByText("ending 4567")).toBeVisible();
  await page.getByLabel("SMS code").fill("123456");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Please agree to the privacy notice.")).toBeVisible();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Agree and continue" }).click();

  await expect(page.getByRole("heading", { name: "How you move" })).toBeVisible();
  await noSeriousA11yIssues(page);
  await page.getByRole("radio", { name: "Bicycle" }).click();
  await page.getByLabel("First name").fill("Idara");
  await page.getByLabel("Last name").fill("Udo");
  await page.getByRole("button", { name: "Continue" }).click();

  await expect(page.getByRole("heading", { name: "Your NIN and a selfie" })).toBeVisible();
  await page.getByLabel("NIN (11 digits)").fill("12345678901");
  await page.getByLabel("Your name as it is on your NIN").fill("Idara Udo");
  const cameras = page.locator('input[type="file"]');
  await cameras.nth(0).setInputFiles({ name: "selfie.jpg", mimeType: "image/jpeg", buffer: PHOTO });
  await cameras.nth(1).setInputFiles({ name: "nin.jpg", mimeType: "image/jpeg", buffer: PHOTO });
  await expect(page.getByRole("button", { name: "Retake" })).toHaveCount(2);
  await shot(page, info, "agent-join-id");
  await page.getByRole("button", { name: "Continue" }).click();

  await expect(page.getByRole("heading", { name: "Where we pay you" })).toBeVisible();
  await page.getByLabel("Bank").selectOption("044");
  await page.getByLabel("Account number").fill("0123456789");
  await page.getByRole("button", { name: "Check account" }).click();
  await expect(page.getByText("IDARA UDO")).toBeVisible();
  await page.getByRole("button", { name: "Continue" }).click();

  await expect(page.getByRole("heading", { name: "A guarantor" })).toBeVisible();
  await page.getByLabel("Their full name").fill("Etim Bassey");
  await page.getByLabel("Their phone number").fill("0802 000 1111");
  await page.getByLabel("How you know them").fill("Uncle");
  await page.getByRole("button", { name: "Continue" }).click();

  await expect(page.getByRole("heading", { name: "Check and send" })).toBeVisible();
  await expect(page.getByText("NIN •••• 8901")).toBeVisible();
  await page.getByRole("button", { name: "Send for review" }).click();
  await expect(page.getByRole("heading", { name: "We're checking your details" })).toBeVisible();
  expect(api.posts).toContain("/onboarding/submit");
  await noSeriousA11yIssues(page);
  await expect(page.locator("body")).not.toContainText(/escrow/i);
});

test("an approved agent goes online, accepts an offer, shops with photos, and delivers with the PIN", async ({ page }, info) => {
  test.setTimeout(120_000);
  await atUyo(page);
  const api = await mockAgentApi(page);
  await page.goto("/agent");
  await expect(page.getByRole("heading", { name: /Idara$/ })).toBeVisible();
  await expect(page.getByText("₦1,445")).toBeVisible();
  await page.getByRole("switch", { name: "Offline" }).click();
  await expect(page.getByRole("switch", { name: "Online" })).toBeVisible();

  // The offer: what you earn, a countdown, accept.
  const offer = page.getByRole("dialog", { name: "₦1,445" });
  await expect(offer).toBeVisible({ timeout: 15_000 });
  await expect(offer.getByText("2 items · budget ₦5,400")).toBeVisible();
  // The offer screen shows the delivery area (board agent-offer); "near" is for job alerts only.
  await expect(offer.getByText("Deliver to")).toBeVisible();
  await expect(offer.getByText("Ewet Housing · 2.1 km")).toBeVisible();
  await expect(offer.getByText("Itam market")).toHaveCount(0);
  await expect(offer.getByRole("timer")).toBeVisible();
  await shot(page, info, "agent-offer");
  await noSeriousA11yIssues(page);
  await offer.getByRole("button", { name: "Accept" }).click();

  // Start shopping: a live selfie and the location release the first money.
  await expect(page).toHaveURL(new RegExp(`/agent/orders/${ORDER}$`));
  await expect(page.getByRole("heading", { name: "Start shopping" })).toBeVisible();
  await page.locator('input[type="file"]').setInputFiles({ name: "me.jpg", mimeType: "image/jpeg", buffer: PHOTO });
  await expect(page.getByText("₦2,700 is on its way")).toBeVisible();
  await page.getByRole("button", { name: "Open the list" }).click();

  // Shopping: buy Garri within the limit.
  await expect(page.getByText("Released ₦2,700")).toBeVisible();
  await expect(page.getByRole("button", { name: "Done shopping · 2 left" })).toBeDisabled();
  await shot(page, info, "agent-shopping");
  await noSeriousA11yIssues(page);
  await page.getByRole("button", { name: /^Garri/ }).click();
  const sheet = page.getByRole("dialog", { name: "Garri" });
  await sheet.locator('input[type="file"]').setInputFiles({ name: "garri.jpg", mimeType: "image/jpeg", buffer: PHOTO });
  await sheet.getByLabel("Total price paid").fill("2,800");
  await sheet.getByRole("button", { name: "Bought it" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);

  // Crayfish costs more than the limit: ask the customer first, then buy.
  await page.getByRole("button", { name: /^Crayfish/ }).click();
  const cray = page.getByRole("dialog", { name: "Crayfish" });
  await cray.locator('input[type="file"]').setInputFiles({ name: "cray.jpg", mimeType: "image/jpeg", buffer: PHOTO });
  await cray.getByLabel("Total price paid").fill("2700");
  await expect(cray.getByText("₦300 over the customer's limit.")).toBeVisible();
  await expect(cray.getByRole("button", { name: "Bought it" })).toHaveCount(0);
  await shot(page, info, "agent-buy-item");
  await noSeriousA11yIssues(page);
  await cray.getByRole("button", { name: "Ask customer to approve ₦300" }).click();
  await expect(page.getByText("OK to buy")).toBeVisible();
  await page.getByRole("button", { name: /^Crayfish/ }).click();
  const again = page.getByRole("dialog", { name: "Crayfish" });
  await again.locator('input[type="file"]').setInputFiles({ name: "cray.jpg", mimeType: "image/jpeg", buffer: PHOTO });
  await again.getByLabel("Total price paid").fill("2700");
  await again.getByRole("button", { name: "Bought it" }).click();
  await page.getByRole("button", { name: "Done shopping", exact: true }).click();

  // Deliver: at the gate, a wrong PIN shows the tries left; the right one completes.
  await page.getByRole("button", { name: "I'm at the gate" }).click();
  await expect(page.getByRole("heading", { name: "At the gate: delivery PIN" })).toBeVisible();
  await page.getByLabel("Delivery PIN").fill("1111");
  await page.getByRole("button", { name: "Complete delivery" }).click();
  await expect(page.getByText("That PIN is wrong. 2 tries left.")).toBeVisible();
  await shot(page, info, "agent-deliver");
  await noSeriousA11yIssues(page);
  await page.getByLabel("Delivery PIN").fill("4821");
  await page.getByRole("button", { name: "Complete delivery" }).click();
  await expect(page.getByRole("heading", { name: "Delivered", exact: true })).toBeVisible();
  expect(api.posts).toEqual(expect.arrayContaining([`/orders/${ORDER}/check-in`, `/orders/${ORDER}/approvals`, `/orders/${ORDER}/complete`]));

  // The wallet shows the fees.
  await page.getByRole("navigation", { name: "Agent" }).getByRole("link", { name: "Wallet" }).click();
  await expect(page.getByText("Fees for an order")).toBeVisible();
  await page.getByRole("button", { name: "Withdraw now" }).click();
  await expect(page.getByText("₦1,435")).toBeVisible();
  await shot(page, info, "agent-wallet");
  await noSeriousA11yIssues(page);
  await expect(page.locator("body")).not.toContainText(/escrow/i);
});

test("a walker hands the bags to a rider: the code, the rider picks up with it and delivers with the PIN", async ({ page }, info) => {
  test.setTimeout(120_000);
  await atUyo(page);
  const api = await mockAgentApi(page);
  // The walker has bought everything; Done shopping's checks offer a hand-off.
  Object.assign(api, { orderStatus: "shopping", released: 540_000, proven: 540_000, canHandOff: true });
  for (const item of api.items) Object.assign(item, { state: "bought", paid_kobo: 270_000 });
  await page.goto(`/agent/orders/${ORDER}`);
  await page.getByRole("button", { name: "Too heavy? Hand off to a rider" }).click();
  await expect(page.getByText("Finding a rider…")).toBeVisible();
  await expect(page.getByLabel("Hand-off code 5 1 7 3")).toBeVisible();
  await expect(page.getByText("Itam Junction · nearest to you")).toBeVisible();

  // A rider accepts: the walker sees who is coming.
  api.handoff = {
    ...api.handoff,
    stage: "rider_coming",
    rider: { first_name: "Emem", vehicle: "motorbike", rating_tenths: 47, distance_m: 1200, eta_minutes: 4, lat: 5.04, lng: 7.9 },
  };
  await page.reload();
  await expect(page.getByText(/Emem · Motorbike/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Choose another rider" })).toBeVisible();
  await shot(page, info, "agent-find-rider");
  await noSeriousA11yIssues(page);

  // The rider's side: no code shown; a wrong code shows the tries left, the right one moves the bags.
  api.handoff = { ...api.handoff, role: "rider", code: null, rider: null, shopper_first_name: "Idara" };
  await page.reload();
  await expect(page.getByText("Pick up from Idara at")).toBeVisible();
  await expect(page.getByLabel(/^Hand-off code \d/)).toHaveCount(0);
  await page.getByLabel("Hand-off code").fill("1111");
  await page.getByRole("button", { name: "I have the bags" }).click();
  await expect(page.getByText("That code is wrong. 4 tries left.")).toBeVisible();
  await shot(page, info, "rider-pickup");
  await noSeriousA11yIssues(page);
  await page.getByLabel("Hand-off code").fill("5173");
  await page.getByRole("button", { name: "I have the bags" }).click();

  // Then the rider delivers like any agent: at the gate, the customer's PIN.
  await page.getByRole("button", { name: "I'm at the gate" }).click();
  await page.getByLabel("Delivery PIN").fill("4821");
  await page.getByRole("button", { name: "Complete delivery" }).click();
  await expect(page.getByRole("heading", { name: "Delivered", exact: true })).toBeVisible();
  expect(api.posts).toEqual(expect.arrayContaining([`/orders/${ORDER}/hand-off`, `/orders/${ORDER}/pickup`, `/orders/${ORDER}/complete`]));
});

test("a report at the gate: the agent sends their side, and an ops admin upholds it with the agent at fault", async ({ page }, info) => {
  test.setTimeout(120_000);
  await atUyo(page);
  const agentApi = await mockAgentApi(page);
  await page.goto("/agent/disputes/dp-1");
  await expect(page.getByRole("heading", { name: "Problem reported" })).toBeVisible();
  await expect(page.getByText("Crayfish reported wrong item.")).toBeVisible();
  await expect(page.getByText("“This is prawns, not crayfish”")).toBeVisible();
  // Never the wallet: an at-fault refund is owed from half of later earnings.
  await expect(page.getByText(/your wallet isn.t touched/)).toBeVisible();
  await page.getByLabel(/Your side/).fill("The trader said it was crayfish; I sent the photo.");
  await page.getByRole("button", { name: "Send my side" }).click();
  await expect(page.getByText("Your reply")).toBeVisible();
  await shot(page, info, "agent-dispute");
  await noSeriousA11yIssues(page);
  await expect(page.locator("body")).not.toContainText(/escrow/i);

  // The admin board: the evidence, the reply, then Uphold with Agent selection as the fault.
  await mockAuthApi(page, { signedIn: true, role: "ops" });
  const now = new Date().toISOString();
  const row = {
    id: "dp-1", code: "D-1", order_id: ORDER, order_code: "RN-2046", stage: "at_gate", status: "open", escalated: false,
    claimed_kobo: 270_000, items: 1, created_at: now, decide_due_at: now, minutes_left: 42,
  };
  const detail = {
    row, customer_note: "This is prawns, not crayfish", items: [{ item_id: "i-crayfish", name: "Crayfish", reason: "wrong_item", cost_kobo: 270_000 }],
    customer_photo_urls: ["https://media.test/dispute/1.jpg"],
    replies: [{ agent_id: AGENT, role: "shopping_agent", text: String(agentApi.dispute.my_reply) }],
    evidence: { items: [{ item_id: "i-crayfish", purchases: [{ purchase_id: "pu-1", price_kobo: 270_000, at: now, place: "Itam Market", tranche: 1 }], chat: [] }], agents: { shopping_agent: { at_fault_30d: 0 } }, customer_history: { orders: 4 }, photos_at: [now] },
    purchase_photo_urls: { "pu-1": "https://media.test/buy/cray.jpg" }, agents: { shopping_agent: "Idara" },
    rule_check: { reasons_ok: true, bought_only: true, photo_ok: true, max_refund_kobo: 270_000 },
    refund_to: "card", fault: null, fault_cause: null, refund_kobo: null, note_to_customer: null, decided_by: null, decided_at: null,
  };
  let decision: Record<string, unknown> | null = null;
  await page.route(`${API}/v1/admin/disputes**`, async (route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return reply(route, 204);
    const path = new URL(req.url()).pathname;
    if (path === "/v1/admin/disputes") return reply(route, 200, { items: [row], next_cursor: null, open_count: row.status === "open" ? 1 : 0 });
    if (path === "/v1/admin/disputes/dp-1") return reply(route, 200, detail);
    if (path === "/v1/admin/disputes/dp-1/decide") {
      decision = req.postDataJSON() as Record<string, unknown>;
      Object.assign(row, { status: String(decision.outcome) });
      Object.assign(detail, { fault: decision.fault, fault_cause: decision.fault_cause, refund_kobo: 270_000, decided_by: "ops", decided_at: now });
      return reply(route, 200, detail);
    }
    return reply(route, 404, { title: "Not mocked", status: 404, detail: path });
  });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/admin/disputes");
  await expect(page.getByRole("heading", { name: /RN-2046 · Crayfish wrong item/ })).toBeVisible();
  await expect(page.getByText("\"The trader said it was crayfish; I sent the photo.\"")).toBeVisible();
  await page.getByLabel("Fault (sets penalty points)").selectOption("agent_selection");
  await page.getByRole("radio", { name: "Uphold · refund ₦2,700" }).check();
  await page.getByLabel(/Note to customer/).fill("Sorry, your agent picked the wrong item.");
  await shot(page, info, "admin-dispute");
  await page.getByRole("button", { name: "Resolve and notify" }).click();
  await expect.poll(() => decision).toMatchObject({ outcome: "upheld", fault: "shopping_agent", fault_cause: "selection", refund_kobo: null });
  await expect(page.getByRole("button", { name: "Resolve and notify" })).toHaveCount(0);
});

test("an ops admin reviews an application and approves it", async ({ page }) => {
  await mockAuthApi(page, { signedIn: true, role: "ops" });
  const detail = {
    id: AGENT, name: "Idara Udo", phone_last4: "4567", status: "in_review", tier: "T0", transport_mode: "bicycle", channel: "pwa", online: false,
    last_seen_at: null, tranche_cap_kobo: 500_000, submitted_at: "2026-12-08T09:00:00Z", bank_name_matches: true, guarantor_confirmed: false, on_order: null,
    first_name: "Idara", last_name: "Udo", nin_last4: "8901", nin_name: "IDARA UDO", bank_name: "Access Bank", account_last4: "6789", account_name: "IDARA UDO",
    name_match_bp: 10_000, bank_fix_reason: null, guarantor_name: "Etim Bassey", guarantor_phone_last4: "1111", guarantor_relationship: "Uncle",
    consent_version: "2026-12", consent_at: "2026-12-08T08:50:00Z", reject_reason: null, suspend_reason: null, admin_note: null,
    checks: [{ label: "Bank name matches NIN", state: "pass", detail: null }, { label: "Guarantor called", state: "pending", detail: null }],
    blockers: ["guarantor"], blocker_messages: ["Call the guarantor"], has_selfie: true, has_document: true, can_see_documents: true, events: [{ kind: "submitted", at: "2026-12-08T09:00:00Z" }],
  };
  const actions: string[] = [];
  await page.route(`${API}/v1/admin/agents**`, async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/v1/admin/agents") return reply(route, 200, { items: [detail], counts: { kyc: 1, all: 1, online: 0, suspended: 0 }, next_cursor: null });
    if (path === `/v1/admin/agents/${AGENT}`) return reply(route, 200, detail);
    const action = path.split("/").pop()!;
    actions.push(action);
    if (action === "guarantor-confirmed") Object.assign(detail, { guarantor_confirmed: true, blockers: [], blocker_messages: [] });
    if (action === "approve") detail.status = "active";
    return reply(route, 200, detail);
  });
  await page.goto("/admin/agents");
  await page.getByRole("link", { name: "Idara Udo" }).click();
  await expect(page.getByRole("button", { name: "Approve" })).toBeDisabled();
  await page.getByRole("button", { name: "Guarantor called and confirmed" }).click();
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("active", { exact: true })).toBeVisible();
  expect(actions).toEqual(["guarantor-confirmed", "approve"]);
  await noSeriousA11yIssues(page);
});
