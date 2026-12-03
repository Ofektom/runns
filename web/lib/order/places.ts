/**
 * Saved delivery spots (Home, Office, named places) on the device. After the phone code they
 * also go to the customer record (checkout sends them; the response brings back the full list).
 */
import { useSyncExternalStore } from "react";

import type { SavedPlace } from "@/lib/api/types";

const KEY = "runns.places.v1";
const MAX = 10;
const listeners = new Set<() => void>();
let cached: SavedPlace[] | null = null;
const EMPTY: SavedPlace[] = [];

function read(): SavedPlace[] {
  if (cached) return cached;
  try {
    const raw = window.localStorage.getItem(KEY);
    const value = raw ? (JSON.parse(raw) as unknown) : [];
    cached = Array.isArray(value)
      ? (value as SavedPlace[]).filter((p) => p && typeof p.label === "string" && typeof p.lat === "number")
      : [];
  } catch {
    cached = [];
  }
  return cached;
}

function write(places: SavedPlace[]): void {
  cached = places.slice(0, MAX);
  try {
    window.localStorage.setItem(KEY, JSON.stringify(cached));
  } catch {
    // blocked or full: keep them for this visit
  }
  listeners.forEach((l) => l());
}

export function savedPlaces(): SavedPlace[] {
  return read();
}

export function savePlace(place: SavedPlace): void {
  const label = place.label.trim().slice(0, 40);
  if (!label) return;
  write([{ ...place, label }, ...read().filter((p) => p.label.toLowerCase() !== label.toLowerCase())]);
}

export function mergePlaces(fromServer: SavedPlace[]): void {
  const byLabel = new Map(read().map((p) => [p.label.toLowerCase(), p]));
  for (const p of fromServer) byLabel.set(p.label.toLowerCase(), p);
  write([...byLabel.values()]);
}

export function useSavedPlaces(): SavedPlace[] {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    read,
    () => EMPTY,
  );
}
