/**
 * The order being put together, kept on the device until checkout (Phase 2.1).
 *
 * localStorage (`runns.draft.v2`) so a reload, a closed tab or a phone call doesn't lose the
 * list; sessionStorage, then memory, when storage is blocked or full. Every read and write
 * is in try/catch. Back never loses anything: each step only adds to the draft. Cleared once
 * checkout succeeds. The server holds the priced order (draft cookie) from the items step on.
 */
import { useSyncExternalStore } from "react";

import type { ParsedRow, ReorderItem } from "@/lib/api/types";
import { formatQuantity } from "@/lib/money";

/** A way the item is sold in the city ("cup", "custard bucket"), with its own price. */
export type UnitOption = { name: string; priceKobo: number | null };

export type DraftItem = {
  key: string;
  text: string; // what the customer wrote, or the catalog name
  name: string;
  itemId: string | null;
  unit: string | null;
  unitPriceKobo: number | null; // index price per unit near the delivery spot, when known
  mode: "spend" | "quantity";
  capKobo: number | null;
  quantity: number; // in the item's unit, for "quantity"
  estKobo: number | null; // the server's estimate for that quantity (price + buffer)
  isSample: boolean;
  // How much the customer wants of a spend-up-to item, in their own words ("10 cups").
  // Sent with the item's text so the agent sees it. Absent on drafts saved before it existed.
  howMuch?: string;
  // Every unit the item is sold in here, each priced on its own (units are never converted).
  units?: UnitOption[];
};

export type DeliverySpot = {
  lat: number;
  lng: number;
  landmark: string;
  label: string | null;
  address_text?: string | null; // what the customer confirmed (editable)
  place_id?: string | null; // Google, when they picked a suggestion
};

/** A place the customer wants the items bought from (4B §3.17). Optional: without it the agent
 * buys wherever the list and budget are met. */
export type BuyFrom = { label: string; lat: number; lng: number; place_id?: string | null };

export type Draft = {
  v: 2;
  listText: string;
  items: DraftItem[];
  readSource: "text" | "voice" | "photo" | "pdf" | null;
  delivery: DeliverySpot | null;
  deliveryFrom: "device" | "map" | "saved" | null;
  slot: string | null;
  vehicle: string | null;
  agent: string; // "best_match" or an agent ref
  note: string;
  noteVoice: boolean;
  savedAsked: boolean; // this order already asked "Deliver to a saved place?"
  buyFrom?: BuyFrom | null; // absent on drafts saved before 4B
};

export const EMPTY_DRAFT: Draft = {
  v: 2,
  listText: "",
  items: [],
  readSource: null,
  delivery: null,
  deliveryFrom: null,
  slot: null,
  vehicle: null,
  agent: "best_match",
  note: "",
  noteVoice: false,
  savedAsked: false,
};

export const DRAFT_KEY = "runns.draft.v2";
const listeners = new Set<() => void>();
let cached: Draft | null = null;
let memory: string | null = null;
let touched = false; // the draft was changed since this page load

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

function stores(): Store[] {
  const found: Store[] = [];
  try {
    if (typeof window !== "undefined" && window.localStorage) found.push(window.localStorage);
  } catch {
    // blocked (some in-app browsers)
  }
  try {
    if (typeof window !== "undefined" && window.sessionStorage) found.push(window.sessionStorage);
  } catch {
    // blocked
  }
  found.push({
    getItem: () => memory,
    setItem: (_k: string, v: string) => {
      memory = v;
    },
    removeItem: () => {
      memory = null;
    },
  });
  return found;
}

/** Parse stored JSON into a valid draft; anything corrupt or from an old version is dropped. */
export function parseDraft(raw: string | null): Draft {
  if (!raw) return EMPTY_DRAFT;
  try {
    const value = JSON.parse(raw) as Partial<Draft>;
    if (!value || typeof value !== "object" || value.v !== 2) return EMPTY_DRAFT;
    return { ...EMPTY_DRAFT, ...value, items: Array.isArray(value.items) ? value.items : [] };
  } catch {
    return EMPTY_DRAFT;
  }
}

function read(): Draft {
  if (cached) return cached;
  for (const store of stores()) {
    try {
      const raw = store.getItem(DRAFT_KEY);
      if (raw) {
        cached = parseDraft(raw);
        return cached;
      }
    } catch {
      // try the next store
    }
  }
  cached = EMPTY_DRAFT;
  return cached;
}

function write(draft: Draft): void {
  const raw = JSON.stringify(draft);
  for (const store of stores()) {
    try {
      store.setItem(DRAFT_KEY, raw);
      return; // the first store that takes it wins
    } catch {
      // full or blocked: try the next one
    }
  }
}

export function getDraft(): Draft {
  return read();
}

export function setDraft(update: Partial<Draft> | ((draft: Draft) => Partial<Draft>)): void {
  const current = read();
  const next: Draft = { ...current, ...(typeof update === "function" ? update(current) : update), v: 2 };
  cached = next;
  touched = true;
  write(next);
  listeners.forEach((listener) => listener());
}

export function clearDraft(): void {
  cached = EMPTY_DRAFT;
  touched = true;
  for (const store of stores()) {
    try {
      store.removeItem(DRAFT_KEY);
    } catch {
      // ignore
    }
  }
  listeners.forEach((listener) => listener());
}

/** For tests: forget the in-memory copy so the next read goes to storage. */
export function resetDraftCache(): void {
  cached = null;
  memory = null;
  touched = false;
}

/** True once the draft has been changed since the page loaded (the customer is mid-flow). */
export function draftTouched(): boolean {
  return touched;
}

/** An unfinished order is kept on this device: a list typed or read, not yet checked out. */
export function hasProgress(draft: Draft): boolean {
  return draft.items.length > 0 || draft.listText.trim() !== "";
}

/** Where "Continue" takes the customer: the furthest step their draft (and the server's
 * order, when it is still open) reached. */
export function resumePath(draft: Draft, serverOrderOpen: boolean): string {
  if (!draft.items.length) return "/order";
  if (!draft.delivery) return "/order/items";
  return serverOrderOpen ? "/order/agent" : "/order/location";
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

/** The order's details for the API. A place to buy from only when the customer named one. */
export function toDetails(draft: Draft): Record<string, unknown> {
  return {
    delivery: draft.delivery
      ? {
          lat: draft.delivery.lat,
          lng: draft.delivery.lng,
          landmark: draft.delivery.landmark.slice(0, 200) || null,
          address_text: draft.delivery.address_text?.slice(0, 200) || null,
          place_id: draft.delivery.place_id || null,
        }
      : null,
    slot: draft.slot,
    buy_from: draft.buyFrom
      ? { label: draft.buyFrom.label.slice(0, 120), lat: draft.buyFrom.lat, lng: draft.buyFrom.lng, place_id: draft.buyFrom.place_id || null }
      : null,
    items: draft.items.map((item) => ({
      text: itemText(item).slice(0, 160),
      item_id: item.itemId,
      unit: item.unit,
      cap_kobo: byIndexQuantity(item) ? null : item.capKobo,
      quantity_milli: byIndexQuantity(item) ? Math.round(item.quantity * 1000) : null,
    })),
  };
}

/** Bought by quantity at a price-list price (estimated by the server). A quantity of something
 * not in the price list ("3 custard" of a typed item) still needs the most to spend. */
export function byIndexQuantity(item: DraftItem): boolean {
  return item.mode === "quantity" && Boolean(item.itemId);
}

/** The line the agent reads: what the customer wants, in their words when we can't price it. */
export function itemText(item: DraftItem): string {
  if (item.mode === "quantity" && !item.itemId) {
    const amount = `${Number.isInteger(item.quantity) ? item.quantity : item.quantity.toString()} ${item.unit ?? ""}`.trim();
    return `${item.name} (${amount})`;
  }
  if (item.mode === "spend" && item.howMuch !== undefined) {
    const howMuch = item.howMuch.trim();
    return howMuch ? `${item.name} (${howMuch})` : item.name;
  }
  return item.text || item.name;
}

// Market words said the same for one or many ("2 mudu", "3 kg").
const SAME_PLURAL = new Set(["mudu", "madu", "derica", "congo", "kg", "kilo", "l", "ltr", "pcs", "pc"]);

/** "10 cups" from a parsed quantity and unit; the unit is plural when the amount isn't 1. */
export function describeQuantity(quantityMilli: number | null, unit: string | null): string {
  if (!quantityMilli) return "";
  const amount = formatQuantity(quantityMilli);
  if (!unit) return amount;
  const plural =
    quantityMilli === 1000 || unit.endsWith("s") || SAME_PLURAL.has(unit) ? unit : /(ch|sh|x)$/.test(unit) ? `${unit}es` : `${unit}s`;
  return `${amount} ${plural}`;
}

/** Money an item adds to the shopping budget: the cap, or the server's estimate. */
export function itemBudgetKobo(item: DraftItem): number {
  return byIndexQuantity(item) ? (item.estKobo ?? 0) : (item.capKobo ?? 0);
}

export function basketKobo(items: DraftItem[]): number {
  return items.reduce((sum, item) => sum + itemBudgetKobo(item), 0);
}

/** An item that can't be priced yet: no spend set and no price-list estimate. */
export function needsSpend(item: DraftItem): boolean {
  return byIndexQuantity(item) ? item.estKobo === null : !item.capKobo;
}

/** A parsed list line as a draft item: spend-up-to when it has an amount, else by quantity. */
export function fromRow(row: ParsedRow): DraftItem {
  const priced = row.matched && row.unit_price_kobo !== null && row.reason === null;
  // A quantity we can't price ("rice 2 mudu") stays a quantity, in the customer's unit, and asks for a spend.
  const mode = row.cap_kobo !== null || (!priced && !row.quantity_milli) ? "spend" : "quantity";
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
    howMuch: "",
    units: (row.units ?? []).map((u) => ({ name: u.name, priceKobo: u.price_kobo })),
  };
}

/** A line of a past order as a draft item ("Order this again"). Prices are worked out
 * afresh: a quantity item gets a new estimate on the items step. */
export function fromPastItem(item: ReorderItem): DraftItem {
  const quantity = item.cap_kobo === null && item.item_id !== null && item.quantity_milli !== null;
  return {
    key: newItemKey(),
    text: item.text,
    name: item.name,
    itemId: item.item_id,
    unit: item.unit,
    unitPriceKobo: null,
    mode: quantity ? "quantity" : "spend",
    capKobo: quantity ? null : item.cap_kobo,
    quantity: quantity ? (item.quantity_milli as number) / 1000 : 1,
    estKobo: null,
    isSample: false,
  };
}
