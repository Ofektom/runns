"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";

import type { MapHandle } from "@/components/map/map-view";

const MapView = dynamic(() => import("@/components/map/map-view"), { ssr: false });

/**
 * customer-location: a full map with a fixed pin in the middle; the customer drags the MAP,
 * not the pin. `onChange` fires 400 ms after the map stops moving.
 */
export function CentrePinPicker({
  point,
  onChange,
  onUnavailable,
  flyTo,
}: {
  point: { lat: number; lng: number } | null;
  onChange: (lat: number, lng: number) => void;
  onUnavailable: () => void;
  flyTo: { lat: number; lng: number; key: number } | null; // search result or locate-me
}) {
  const map = useRef<MapHandle | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [hint, setHint] = useState(true);
  const changed = useRef(onChange);
  useEffect(() => {
    changed.current = onChange;
  }, [onChange]);

  useEffect(() => {
    if (flyTo && map.current) map.current.jumpTo({ center: [flyTo.lng, flyTo.lat], zoom: 16 });
  }, [flyTo]);

  return (
    <div className="absolute inset-0">
      <MapView
        label="Map. Drag the map to place the pin on your gate."
        center={point}
        zoom={point ? 16 : 13}
        onReady={(m) => {
          map.current = m;
        }}
        onUnavailable={onUnavailable}
        onMoveEnd={(c) => {
          setHint(false);
          if (timer.current) clearTimeout(timer.current);
          timer.current = setTimeout(() => changed.current(c.lat, c.lng), 400);
        }}
      />
      <div aria-hidden="true" className="pointer-events-none absolute top-1/2 left-1/2 flex -translate-x-1/2 -translate-y-full flex-col items-center">
        {hint ? (
          <span className="mb-2 rounded-xl bg-ink px-3 py-2 text-sm font-semibold whitespace-nowrap text-white">
            Drag the map to place the pin
          </span>
        ) : null}
        <svg width="44" height="56" viewBox="0 0 44 56">
          <path d="M22 54s18-17 18-31A18 18 0 0 0 4 23c0 14 18 31 18 31z" fill="#075E54" />
          <circle cx="22" cy="22" r="7" fill="#fff" />
        </svg>
        <span className="-mt-1 size-3 rounded-full bg-bright/70" />
      </div>
    </div>
  );
}
