/// <reference types="google.maps" />
/**
 * Google Maps in the browser (Phase 2.2), behind `maps.provider` / `maps.tracking_provider`.
 *
 * The script is added only when a screen's provider is "google"; with "osm" nothing from
 * Google loads. Any failure (bad key, quota, 403/429, a load timeout, or a cap the server
 * says is reached) makes the screen use OpenStreetMap for the rest of its session, and is
 * reported to /v1/telemetry/maps so admins see today's count. Google's results are never
 * shown on the OpenStreetMap map.
 */
import { API_BASE } from "@/lib/api/client";

export type Sku = "dynamic_maps" | "geocoding" | "autocomplete" | "place_details";

export class GoogleUnavailable extends Error {
  constructor(public reason: string) {
    super(`Google Maps unavailable: ${reason}`);
  }
}

const SCRIPT_ID = "google-maps-js";
const LOAD_TIMEOUT_MS = 8_000;
let loading: Promise<typeof google.maps> | null = null;

export function browserKey(raw: string | undefined = process.env.NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY): string | null {
  const key = raw?.trim();
  return key ? key : null;
}

/** Quota, auth and permission failures: switch to OpenStreetMap. */
export function fallbackReason(error: unknown): string {
  const text = String(error instanceof Error ? error.message : error);
  for (const reason of ["OVER_QUERY_LIMIT", "REQUEST_DENIED", "OVER_DAILY_LIMIT", "403", "429"]) {
    if (text.includes(reason)) return reason.toLowerCase();
  }
  return error instanceof GoogleUnavailable ? error.reason : "error";
}

/** Load Maps JS once per page (Places and Geocoding libraries). Rejects on failure or timeout. */
export function loadGoogle(key: string): Promise<typeof google.maps> {
  if (loading) return loading;
  loading = new Promise<typeof google.maps>((resolve, reject) => {
    const w = window as unknown as Record<string, unknown>;
    const timer = window.setTimeout(() => reject(new GoogleUnavailable("timeout")), LOAD_TIMEOUT_MS);
    w.gm_authFailure = () => {
      window.clearTimeout(timer);
      reject(new GoogleUnavailable("auth_failure"));
    };
    w.__runnsGoogleReady = () => {
      window.clearTimeout(timer);
      const maps = (window as unknown as { google?: typeof google }).google?.maps;
      if (maps) resolve(maps);
      else reject(new GoogleUnavailable("no_maps"));
    };
    const script = document.createElement("script");
    script.id = SCRIPT_ID;
    script.async = true;
    script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(key)}&v=weekly&loading=async&libraries=places,geocoding&callback=__runnsGoogleReady`;
    script.onerror = () => {
      window.clearTimeout(timer);
      reject(new GoogleUnavailable("script_error"));
    };
    document.head.appendChild(script);
  }).catch((error: unknown) => {
    loading = null; // a later screen may try again
    throw error;
  });
  return loading;
}

function post(body: Record<string, unknown>): void {
  try {
    void fetch(`${API_BASE}/v1/telemetry/maps`, {
      method: "POST",
      keepalive: true,
      credentials: "include",
      headers: { "Content-Type": "application/json", "X-Requested-With": "runns-web" },
      body: JSON.stringify(body),
    }).catch(() => undefined);
  } catch {
    // reporting must never break the screen
  }
}

/** Count Google calls for the daily caps (counts only, no coordinates or text). */
export function reportUsage(sku: Sku, count = 1): void {
  post({ kind: "usage", sku, count });
}

/** Record a fallback to OpenStreetMap. */
export function reportFallback(screen: string, reason: string): void {
  post({ kind: "error", screen, reason: reason.slice(0, 40) });
}
