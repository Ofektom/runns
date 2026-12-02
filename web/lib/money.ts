/** Naira from integer kobo, for display only (CLAUDE.md rule 1): 123450 -> "₦1,234". */
export function formatNaira(kobo: number | null | undefined): string {
  if (kobo === null || kobo === undefined) return "₦0";
  const sign = kobo < 0 ? "-" : "";
  const naira = Math.trunc(Math.abs(kobo) / 100);
  return `${sign}₦${naira.toLocaleString("en-NG")}`;
}

/** "₦1,500" or "1500" typed by a customer -> kobo; null when it isn't a positive amount. */
export function parseNairaInput(value: string): number | null {
  const digits = value.replace(/[₦,\s]/g, "");
  if (!/^\d+$/.test(digits)) return null;
  const naira = Number(digits);
  return naira > 0 ? naira * 100 : null;
}

export function formatQuantity(milli: number | null | undefined): string {
  if (!milli) return "1";
  const value = milli / 1000;
  return Number.isInteger(value) ? String(value) : value.toString();
}

export function formatKm(metres: number | null | undefined): string {
  return `${((metres ?? 0) / 1000).toFixed(1)} km`;
}
