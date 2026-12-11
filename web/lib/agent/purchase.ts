import { formatNaira, formatQuantity } from "@/lib/money";

/** The quantity the limit buys at the index price (rice: ₦3,000 ÷ ₦600 = 5 cups), in milli-units. */
export function suggestedQuantityMilli(item: { quantity_milli: number | null; unit_price_kobo: number | null; limit_kobo: number }): number | null {
  if (item.quantity_milli) return item.quantity_milli;
  if (!item.unit_price_kobo || item.limit_kobo <= 0) return null;
  const units = Math.floor(item.limit_kobo / item.unit_price_kobo);
  return units > 0 ? units * 1000 : null;
}

/** "Rice · 5 cups · ₦3,000 · ₦600 a cup": read back before saving. */
export function purchaseSummary(name: string, priceKobo: number | null, qtyMilli: number | null, unit: string | null): string | null {
  if (priceKobo === null) return null;
  const parts = [name];
  if (qtyMilli) parts.push(`${grouped(qtyMilli)}${unit ? ` ${qtyMilli === 1000 ? unit : plural(unit)}` : ""}`);
  parts.push(formatNaira(priceKobo));
  if (qtyMilli && unit) {
    const each = Math.round((priceKobo * 1000) / qtyMilli);
    parts.push(each < 100 ? `under ₦1 a ${unit}` : `${formatNaira(each)} a ${unit}`);
  }
  return parts.join(" · ");
}

function grouped(milli: number): string {
  return milli % 1000 === 0 ? (milli / 1000).toLocaleString("en-NG") : formatQuantity(milli);
}

function plural(unit: string): string {
  return /s$/.test(unit) ? unit : `${unit}s`;
}
