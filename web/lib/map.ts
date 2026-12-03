/**
 * Map tiles for the customer app (and later Trip mode).
 *
 * Primary: OpenFreeMap (OpenStreetMap data): free, no key, no usage limits, commercial use
 * allowed, attribution added by MapLibre. It has no uptime guarantee, so when its style or
 * tiles fail the map switches to NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL: our own Protomaps
 * extract of Uyo in the public R2 map bucket (`make map-tiles`, `make map-upload`). If that
 * fails too, the page keeps working without a map (pin by device location + landmark).
 * NEXT_PUBLIC_MAP_STYLE_URL switches the primary style without a code change; "off" turns
 * the map off.
 */
export const DEFAULT_MAP_STYLE = "https://tiles.openfreemap.org/styles/liberty";

export function mapStyleUrl(raw: string | undefined | null = process.env.NEXT_PUBLIC_MAP_STYLE_URL): string | null {
  const value = (raw ?? "").trim();
  if (value.toLowerCase() === "off") return null;
  if (!value) return DEFAULT_MAP_STYLE;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.hostname === "localhost" ? url.toString() : null;
  } catch {
    return null;
  }
}

/** The self-hosted fallback style, or null when none is configured. */
export function fallbackStyleUrl(raw: string | undefined | null = process.env.NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL): string | null {
  const value = (raw ?? "").trim();
  if (!value || value.toLowerCase() === "off") return null;
  if (value.startsWith("/")) return value;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.hostname === "localhost" ? url.toString() : null;
  } catch {
    return null;
  }
}

/** The styles to try, in order (primary, then the fallback), without repeats. */
export function mapStyles(): string[] {
  return [...new Set([mapStyleUrl(), fallbackStyleUrl()].filter((s): s is string => Boolean(s)))];
}

export const UYO_CENTRE = { lat: 5.0377, lng: 7.9128 };
