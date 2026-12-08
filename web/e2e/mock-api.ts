import type { Page, Route } from "@playwright/test";

export const API = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

export const ADMIN = {
  id: "0193c0de-0000-7000-8000-000000000001",
  email: "owner@example.com",
  name: "Ofon Owner",
  role: "owner",
  is_active: true,
  totp_enabled: true,
  last_login_at: null,
};

const json = (route: Route, status: number, body: unknown) =>
  route.fulfill({
    status,
    contentType: status >= 400 ? "application/problem+json" : "application/json",
    body: JSON.stringify(body),
  });

const unauthorized = { type: "about:blank", title: "Unauthorized", status: 401, detail: "Sign in to continue." };

type Options = { next?: "totp" | "enrol"; signedIn?: boolean; role?: string };

/** Mock the admin auth API. Returns the codes that were submitted. */
export async function mockAuthApi(page: Page, { next = "totp", signedIn = false, role = ADMIN.role }: Options = {}) {
  const submittedCodes: string[] = [];
  let session = signedIn;
  const tokenBody = () => ({ access_token: "test-access", token_type: "bearer", expires_in: 900, admin: { ...ADMIN, role } });

  await page.route(`${API}/v1/admin/auth/refresh`, (route) =>
    session ? json(route, 200, tokenBody()) : json(route, 401, unauthorized),
  );
  await page.route(`${API}/v1/admin/auth/login`, async (route) => {
    const body = route.request().postDataJSON() as { password: string };
    if (body.password !== "correct-password") {
      return json(route, 401, { ...unauthorized, detail: "Invalid email or password." });
    }
    return json(route, 200, {
      challenge_token: "challenge",
      next,
      otpauth_uri: next === "enrol" ? "otpauth://totp/Runns%20Admin:owner%40example.com?secret=JBSWY3DPEHPK3PXP" : null,
    });
  });
  await page.route(`${API}/v1/admin/auth/totp`, async (route) => {
    const { code } = route.request().postDataJSON() as { code: string };
    submittedCodes.push(code);
    if (code !== "123456") return json(route, 401, { ...unauthorized, detail: "That code is not valid." });
    session = true;
    return json(route, 200, tokenBody());
  });
  await page.route(`${API}/v1/admin/auth/logout`, async (route) => {
    session = false;
    return route.fulfill({ status: 204 });
  });
  return { submittedCodes };
}
