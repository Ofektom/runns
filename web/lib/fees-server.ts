import { cacheLife } from "next/cache";

import type { Fees } from "@/lib/api/types";
import { serverApiBase } from "@/lib/site";

/**
 * The seeded fee bands for the website, fetched on the server and cached for an hour, so the
 * pricing page never drifts from the quote. Null when the API can't be reached (the page then
 * fetches in the browser, or says the exact fees are in the app).
 */
export async function serverFees(): Promise<Fees | null> {
  "use cache";
  cacheLife("hours");
  const base = serverApiBase();
  if (!base) return null;
  try {
    const response = await fetch(`${base}/v1/public/fees`, { headers: { Accept: "application/json" } });
    return response.ok ? ((await response.json()) as Fees) : null;
  } catch {
    return null;
  }
}
