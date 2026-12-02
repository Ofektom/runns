/**
 * Map tiles for the customer web (and later Trip mode and tracking).
 *
 * Default: OpenFreeMap (OpenStreetMap data): free, no key, no usage limits, commercial use
 * allowed, attribution added by MapLibre. It has no uptime guarantee, so the map hides itself
 * if it can't load and the page keeps working without it. NEXT_PUBLIC_MAP_STYLE_URL switches
 * to another style (self-hosted tiles on R2, MapTiler, ...) without a code change; "off"
 * turns the map off.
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
