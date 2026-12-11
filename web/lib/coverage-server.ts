import { cacheLife } from "next/cache";

import type { City } from "@/lib/coverage";
import { serverApiBase } from "@/lib/site";

/**
 * The cities Runns covers (`coverage.cities`), fetched on the server and cached for an hour.
 * An empty list when the API can't be reached: the page then names no city (4B Part A).
 */
export async function serverCities(): Promise<City[]> {
  "use cache";
  cacheLife("hours");
  const base = serverApiBase();
  if (!base) return [];
  try {
    const response = await fetch(`${base}/v1/public/config`, { headers: { Accept: "application/json" } });
    if (!response.ok) return [];
    const body = (await response.json()) as { cities?: City[] };
    return body.cities ?? [];
  } catch {
    return [];
  }
}
