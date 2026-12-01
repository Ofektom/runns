// The /api rewrite, kept free of Next.js imports so it can be unit-tested.
//
// Production: the browser calls /api on the web app's own origin and Vercel forwards to
// API_PROXY_TARGET (set for the Production environment only). That keeps the
// SameSite=Strict refresh cookie first-party, because the web and API hosts are
// different sites until Runns has its own domain. Previews get no target, so /api
// answers 503 and previews show the UI only, never touching production data.
// Locally there is no target and no VERCEL_ENV: the web app calls the API directly at
// NEXT_PUBLIC_API_BASE.

export const PREVIEW_API_UNAVAILABLE_PATH = "/preview-api-unavailable";

export type Rewrite = { source: string; destination: string };

export function apiRewrites(env: Record<string, string | undefined>): Rewrite[] {
  const target = env.API_PROXY_TARGET?.trim().replace(/\/+$/, "");
  if (target) return [{ source: "/api/:path*", destination: `${target}/:path*` }];
  if (env.VERCEL_ENV === "preview") {
    return [{ source: "/api/:path*", destination: PREVIEW_API_UNAVAILABLE_PATH }];
  }
  return [];
}
