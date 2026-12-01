// Target of the /api rewrite on Vercel previews (lib/api-rewrites.ts): previews have no
// API, so every call gets a clear 503 instead of reaching production.

const PROBLEM = {
  type: "about:blank",
  title: "API unavailable on previews",
  status: 503,
  detail: "This preview deployment has no API. Previews show the UI only; use the production URL to sign in.",
};

function unavailable(): Response {
  return Response.json(PROBLEM, {
    status: 503,
    headers: { "Content-Type": "application/problem+json", "Cache-Control": "no-store" },
  });
}

export const GET = unavailable;
export const HEAD = unavailable;
export const POST = unavailable;
export const PUT = unavailable;
export const PATCH = unavailable;
export const DELETE = unavailable;
export const OPTIONS = unavailable;
