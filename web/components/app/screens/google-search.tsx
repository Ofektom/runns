"use client";

/// <reference types="google.maps" />
import { MapPin, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { browserKey, loadGoogle, reportUsage } from "@/lib/maps/google";
import { UYO_CENTRE } from "@/lib/map";

type Suggestion = { text: string; prediction: google.maps.places.PlacePrediction };

/**
 * Address search on Google (maps.provider = google): Places Autocomplete (New) with one
 * session token per search, Nigeria only, biased to 15 km around the pin or device (else
 * Uyo). Picking a suggestion asks Place Details for the Essentials fields only (location,
 * formatted address), which ends the session. Failures call `onFail` (the screen then uses
 * our own list on the OpenStreetMap map, and these suggestions are gone).
 */
export function GoogleSearchBox({
  near,
  biasM,
  debounceMs,
  minChars,
  onPick,
  onFail,
}: {
  near: { lat: number; lng: number } | null;
  biasM: number;
  debounceMs: number;
  minChars: number;
  onPick: (pick: { lat: number; lng: number; address: string | null; placeId: string }) => void;
  onFail: (error: unknown) => void;
}) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<Suggestion[]>([]);
  const token = useRef<google.maps.places.AutocompleteSessionToken | null>(null);
  const fail = useRef(onFail);
  useEffect(() => {
    fail.current = onFail;
  }, [onFail]);

  useEffect(() => {
    const input = q.trim();
    if (input.length < minChars) return;
    const key = browserKey();
    if (!key) return;
    const timer = window.setTimeout(() => {
      void loadGoogle(key)
        .then(async (maps) => {
          const places = maps.places;
          token.current ??= new places.AutocompleteSessionToken();
          reportUsage("autocomplete");
          const { suggestions } = await places.AutocompleteSuggestion.fetchAutocompleteSuggestions({
            input,
            sessionToken: token.current,
            includedRegionCodes: ["ng"],
            locationBias: { center: near ?? UYO_CENTRE, radius: biasM },
          });
          setResults(
            suggestions
              .map((s) => s.placePrediction)
              .filter((p): p is google.maps.places.PlacePrediction => Boolean(p))
              .slice(0, 6)
              .map((prediction) => ({ text: prediction.text.toString(), prediction })),
          );
        })
        .catch((error: unknown) => fail.current(error));
    }, debounceMs);
    return () => window.clearTimeout(timer);
  }, [q, near, biasM, debounceMs, minChars]);

  async function pick(s: Suggestion) {
    setQ("");
    setResults([]);
    try {
      const place = s.prediction.toPlace();
      reportUsage("place_details");
      await place.fetchFields({ fields: ["location", "formattedAddress"] });
      token.current = null; // the session ends with Details
      const loc = place.location;
      if (loc) onPick({ lat: loc.lat(), lng: loc.lng(), address: place.formattedAddress ?? null, placeId: place.id });
    } catch (error) {
      onFail(error);
    }
  }

  const open = q.trim().length >= minChars && results.length > 0;
  return (
    <div className="relative flex-1">
      <label htmlFor="place-search" className="sr-only">
        Search street or area
      </label>
      <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-muted" />
      <input
        id="place-search"
        type="search"
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          if (e.target.value.trim().length < minChars) setResults([]);
        }}
        placeholder="Search street or area"
        autoComplete="off"
        role="combobox"
        aria-expanded={open}
        aria-controls="place-results"
        data-provider="google"
        className="min-h-11 w-full rounded-full bg-card py-3 pr-4 pl-11 text-base shadow-[0_1px_3px_rgba(23,32,27,0.10)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      />
      {open ? (
        <ul id="place-results" role="listbox" className="absolute inset-x-0 top-full z-40 mt-2 max-h-[40dvh] overflow-y-auto rounded-2xl bg-card shadow-lg">
          {results.map((s) => (
            <li key={s.text} role="option" aria-selected={false}>
              <button type="button" className="flex min-h-11 w-full items-center gap-2 px-4 py-2 text-left text-sm hover:bg-ground" onClick={() => void pick(s)}>
                <MapPin aria-hidden="true" className="size-4 text-primary" />
                <span className="flex-1">{s.text}</span>
              </button>
            </li>
          ))}
          <li className="px-4 py-2 text-right text-[11px] text-muted" aria-label="Powered by Google">
            Powered by Google
          </li>
        </ul>
      ) : null}
    </div>
  );
}
