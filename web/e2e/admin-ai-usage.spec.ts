import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Route } from "@playwright/test";

import { API, mockAuthApi } from "./mock-api";

// Admin AI usage (board admin-ai-usage): free providers, fallbacks and rate limits.

const json = (route: Route, body: unknown) =>
  route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });

const BANNER =
  "Groq text hit its free limit 8 times today. Cloudflare Workers AI took over each time and no order waited. " +
  "If this happens every day, it's time to consider a paid tier.";

function usage(range: string) {
  const today = range === "today";
  return {
    range,
    since: "2026-12-10T23:00:00Z",
    orders: 31,
    cost_kobo: 0,
    cost_per_order_kobo: 0,
    target_kobo: 1_500,
    budget_kobo: 2_500,
    calls: today ? 214 : 1_480,
    attempts: today ? 226 : 1_500,
    rules_share_bp: 7_100,
    fallbacks: 9,
    rate_limited: 12,
    rate_limited_bp: 560,
    providers: [
      { provider: "groq", label: "Groq", used_for: "Text: lists", calls: 168, rate_limited: 8, errors: 0, cost_kobo: 0, status: "free_tier" },
      { provider: "groq", label: "Groq", used_for: "Vision: list photos, proof codes", calls: 22, rate_limited: 4, errors: 0, cost_kobo: 0, status: "free_tier" },
      { provider: "groq", label: "Groq Whisper", used_for: "Voice notes", calls: 15, rate_limited: 0, errors: 1, cost_kobo: 0, status: "free_tier" },
      {
        provider: "cloudflare", label: "Cloudflare Workers AI", used_for: "Backup for text, vision, voice", calls: 9, rate_limited: 0,
        errors: 0, cost_kobo: 0, status: "neurons", neurons_used: 3_120, neurons_daily: 10_000,
      },
      { provider: "gemini", label: "Gemini", used_for: "Optional backup", calls: null, rate_limited: null, errors: null, cost_kobo: null, status: "not_set_up" },
    ],
    purposes: [
      { task: "list_text", label: "List matching (typed)", orders: 31, calls: 96, per_order: 3.1, without_ai: "Rules matched 71% of lines" },
      { task: "list_photo", label: "List photos", orders: 6, calls: 6, per_order: 1.0, without_ai: null },
      { task: "voice", label: "Voice notes", orders: 9, calls: 15, per_order: 1.7, without_ai: null },
      { task: "proof_code", label: "Proof codes (WhatsApp agents)", orders: 4, calls: 5, per_order: 1.3, without_ai: "1 sent to Photos to check" },
    ],
    alerts: today ? [BANNER] : [],
  };
}

test("finance sees AI usage: tiles, providers, purposes and the free-limit banner", async ({ page }) => {
  await mockAuthApi(page, { signedIn: true, role: "finance" });
  const asked: string[] = [];
  await page.route(`${API}/v1/admin/ai-usage**`, (route) => {
    const range = new URL(route.request().url()).searchParams.get("range") ?? "today";
    asked.push(range);
    return json(route, usage(range));
  });
  await page.goto("/admin/ai-usage");

  await expect(page.getByRole("heading", { name: "AI usage" })).toBeVisible();
  await expect(page.getByText("Finance · today, 11 Dec · free tiers only (no card)")).toBeVisible();
  await expect(page.getByRole("status")).toContainText("Groq text hit its free limit 8 times today.");
  await expect(page.getByText("Target ≤ ₦15 · cap ₦25")).toBeVisible();
  await expect(page.getByText("after rules handled 71% of lines")).toBeVisible();
  await expect(page.getByText("5.6% of calls")).toBeVisible();
  await expect(page.getByRole("cell", { name: "Groq Whisper" })).toBeVisible();
  await expect(page.getByText("≈3,120 of 10,000 neurons")).toBeVisible();
  await expect(page.getByText("Not set up")).toBeVisible();
  await expect(page.getByText("1 sent to Photos to check")).toBeVisible();
  await expect(page.getByText("Photo checks")).toHaveCount(0); // arrives with Intelligence stage 1
  await expect(page.getByText("Rule questions")).toHaveCount(0);

  await page.getByRole("button", { name: "7 days" }).click();
  await expect(page.getByRole("button", { name: "7 days" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("1,480")).toBeVisible();
  await expect(page.getByRole("status")).toHaveCount(0); // the banner is about today only
  expect(asked).toEqual(["today", "7d"]);

  const results = await new AxeBuilder({ page }).analyze();
  expect(results.violations).toEqual([]);
});

test("support doesn't see AI usage in the admin menu", async ({ page }) => {
  await mockAuthApi(page, { signedIn: true, role: "support" });
  await page.route(`${API}/v1/admin/**`, (route) =>
    route.request().url().includes("/auth/") ? route.fallback() : json(route, []),
  );
  await page.goto("/admin");
  await expect(page.getByRole("link", { name: "Places" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "AI usage" })).toHaveCount(0);
});
