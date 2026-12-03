import { expect, test } from "@playwright/test";

import { ADMIN, mockAuthApi } from "./mock-api";

test.describe("brand wordmark", () => {
  for (const path of ["/", "/agent", "/track/abc123"]) {
    test(`renders as one accessible element on ${path}`, async ({ page }) => {
      await page.goto(path);
      const wordmark = page.getByRole("img", { name: "Runns" });
      await expect(wordmark.first()).toBeVisible();
      await expect(wordmark.first()).toHaveText("runns");
    });
  }

  test("the home page speaks to customers and starts an order", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1, name: "Your market runs, done for you" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Start an order" }).first()).toHaveAttribute("href", "/order");
    await expect(page.getByRole("link", { name: "Become an agent" }).first()).toHaveAttribute("href", "/become-an-agent");
  });

  test("never says escrow on public pages", async ({ page }) => {
    for (const path of ["/", "/how-it-works", "/become-an-agent", "/pricing", "/help", "/terms", "/order", "/order/find", "/privacy", "/agent", "/track/abc123", "/admin/sign-in"]) {
      await page.goto(path);
      await expect(page.locator("body")).not.toContainText(/escrow/i);
    }
  });
});

test("PWA manifest is served", async ({ request }) => {
  const res = await request.get("/manifest.webmanifest");
  expect(res.ok()).toBeTruthy();
  const manifest = await res.json();
  expect(manifest.name).toBe("Runns");
  expect(manifest.scope).toBe("/agent");
  expect((await request.get("/sw.js")).ok()).toBeTruthy();
});

test.describe("admin sign-in", () => {
  test("signed-out visitors are sent to sign-in", async ({ page }) => {
    await mockAuthApi(page);
    await page.goto("/admin");
    await expect(page).toHaveURL(/\/admin\/sign-in$/);
    await expect(page.getByRole("heading", { name: "Admin sign in" })).toBeVisible();
  });

  test("password then TOTP opens the admin shell, and sign out returns", async ({ page }) => {
    await mockAuthApi(page);
    await page.goto("/admin/sign-in");

    await page.getByLabel("Email").fill(ADMIN.email);
    await page.getByLabel("Password").fill("wrong-password");
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByTestId("form-error")).toHaveText("Invalid email or password.");

    await page.getByLabel("Password").fill("correct-password");
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByRole("heading", { name: "Enter your code" })).toBeVisible();
    await expect(page.getByTestId("totp-qr")).toHaveCount(0);

    await page.getByLabel("6-digit code").fill("123456");
    await expect(page).toHaveURL(/\/admin$/);
    const nav = page.getByRole("navigation", { name: "Admin" });
    await expect(nav.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
    await expect(nav.getByText("Live orders")).toBeVisible();
    await expect(page.getByRole("complementary").getByRole("img", { name: "Runns" })).toBeVisible();
    await expect(page.getByText(ADMIN.name)).toBeVisible();

    // A reload keeps the session through the refresh cookie.
    await page.reload();
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();

    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/admin\/sign-in$/);
  });

  test("first sign-in shows the enrolment QR code", async ({ page }) => {
    await mockAuthApi(page, { next: "enrol" });
    await page.goto("/admin/sign-in");
    await page.getByLabel("Email").fill(ADMIN.email);
    await page.getByLabel("Password").fill("correct-password");
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByRole("heading", { name: "Set up two-step sign-in" })).toBeVisible();
    await expect(page.getByTestId("totp-qr").locator("svg")).toBeVisible();
  });

  test("a wrong code shows an error and stays on the code step", async ({ page }) => {
    const { submittedCodes } = await mockAuthApi(page);
    await page.goto("/admin/sign-in");
    await page.getByLabel("Email").fill(ADMIN.email);
    await page.getByLabel("Password").fill("correct-password");
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByLabel("6-digit code").fill("000000");
    await expect(page.getByTestId("form-error")).toHaveText("That code is not valid.");
    expect(submittedCodes).toEqual(["000000"]);
  });
});
