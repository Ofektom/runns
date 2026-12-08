import createClient, { type Middleware } from "openapi-fetch";

import type { paths } from "./schema";

/** `/api` on Vercel (rewritten to the API); the API origin in local development. */
export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000").replace(/\/$/, "");

let accessToken: string | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

/** The in-memory bearer token, for raw uploads that bypass openapi-fetch. */
export function getAccessToken(): string | null {
  return accessToken;
}

const authMiddleware: Middleware = {
  onRequest({ request }) {
    // A custom header that cross-site forms cannot send; required by the cookie endpoints.
    request.headers.set("X-Requested-With", "runns-web");
    if (accessToken && !request.headers.has("Authorization")) {
      request.headers.set("Authorization", `Bearer ${accessToken}`);
    }
    return request;
  },
};

export const api = createClient<paths>({ baseUrl: API_BASE, credentials: "include" });
api.use(authMiddleware);

export type Problem = {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  errors?: Array<{ loc: Array<string | number>; msg: string }>;
};

/** A readable message from an RFC 9457 problem+json body. */
export function problemMessage(error: unknown, fallback = "Something went wrong. Please try again."): string {
  if (error && typeof error === "object") {
    const p = error as Problem;
    if (p.detail) return p.detail;
    if (p.errors?.length) return p.errors[0].msg;
    if (p.title) return p.title;
  }
  return fallback;
}
