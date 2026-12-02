/**
 * What the customer has entered before an order exists (start and list screens), kept in
 * sessionStorage. Once the order is created on the Choose screen, the server is the
 * source of truth and this only remembers the form for editing.
 */
import { useSyncExternalStore } from "react";

import type { ParsedRow } from "@/lib/api/types";

export type DraftItem = {
  key: string;
  text: string; // what the customer typed, or the catalog name
  name: string;
  itemId: string | null;
  unit: string | null;
  unitPriceKobo: number | null; // index price per unit, when known
  mode: "spend" | "quantity";
  capKobo: number | null;
  quantity: number; // in the item's unit, for "quantity"
  estKobo: number | null; // the server's estimate for that quantity (price + buffer)
  isSample: boolean;
};

export type Draft = {
  runType: string;
  delivery: { lat: number; lng: number; landmark: string } | null;
  market: string; // a market slug or "nearest"
  slot: string | null;
  items: DraftItem[];
};

export const EMPTY_DRAFT: Draft = { runType: "market", delivery: null, market: "nearest", slot: null, items: [] };

const KEY = "runns.order.draft";
const listeners = new Set<() => void>();
let cached: Draft | null = null;

function read(): Draft {
  if (cached) return cached;
  try {
    const raw = window.sessionStorage.getItem(KEY);
    cached = raw ? { ...EMPTY_DRAFT, ...(JSON.parse(raw) as Partial<Draft>) } : EMPTY_DRAFT;
  } catch {
    cached = EMPTY_DRAFT;
  }
  return cached;
}

export function setDraft(update: Partial<Draft> | ((draft: Draft) => Partial<Draft>)): void {
  const current = read();
  const next = { ...current, ...(typeof update === "function" ? update(current) : update) };
  cached = next;
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // private mode or full storage: keep it in memory for this page
  }
  listeners.forEach((listener) => listener());
}

export function clearDraft(): void {
  cached = EMPTY_DRAFT;
  try {
    window.sessionStorage.removeItem(KEY);
  } catch {
    // ignore
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The draft, or the empty draft during the server render. */
export function useDraft(): Draft {
  return useSyncExternalStore(subscribe, read, () => EMPTY_DRAFT);
}

let counter = 0;
export function newItemKey(): string {
  counter += 1;
  return `i${Date.now().toString(36)}${counter}`;
}

/** The market run's intake (orders.details) built from the draft. */
export function toDetails(draft: Draft): Record<string, unknown> {
  return {
    market: draft.market,
    delivery: draft.delivery,
    slot: draft.slot,
    items: draft.items.map((item) => ({
      text: item.text.slice(0, 160),
      item_id: item.itemId,
      unit: item.unit,
      cap_kobo: item.mode === "spend" ? item.capKobo : null,
      quantity_milli: item.mode === "quantity" && item.itemId ? Math.round(item.quantity * 1000) : null,
    })),
  };
}

/** Money an item adds to the food budget: the cap, or the server's estimate for the quantity. */
export function itemBudgetKobo(item: DraftItem): number {
  return item.mode === "spend" ? (item.capKobo ?? 0) : (item.estKobo ?? 0);
}

export function basketKobo(items: DraftItem[]): number {
  return items.reduce((sum, item) => sum + itemBudgetKobo(item), 0);
}

/** A parsed list line as a draft item: spend-up-to when it has an amount or no price. */
export function fromRow(row: ParsedRow): DraftItem {
  const priced = row.matched && row.unit_price_kobo !== null && row.reason === null;
  const mode = row.cap_kobo !== null || !priced ? "spend" : "quantity";
  return {
    key: newItemKey(),
    text: row.line,
    name: row.name,
    itemId: row.matched ? (row.item_id ?? null) : null,
    unit: row.unit,
    unitPriceKobo: row.unit_price_kobo,
    mode,
    capKobo: row.cap_kobo,
    quantity: row.quantity_milli ? row.quantity_milli / 1000 : 1,
    estKobo: row.est_kobo,
    isSample: row.is_sample,
  };
}
