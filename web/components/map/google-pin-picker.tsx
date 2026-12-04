"use client";

/// <reference types="google.maps" />
import { useEffect, useRef, useState } from "react";

import { browserKey, loadGoogle, reportUsage } from "@/lib/maps/google";
import { UYO_CENTRE } from "@/lib/map";

/**
 * The location screen on Google (maps.provider = google): a Google map with a fixed centre pin
 * (the customer drags the map), and the address of the pin from Geocoding once the map stops
 * moving. One map per screen session. Any Google failure calls `onFail` so the screen can
 * switch to OpenStreetMap; nothing from Google is drawn on that map.
 */
export function GooglePinPicker({
  point,
  flyTo,
  onChange,
  onAddress,
  onFail,
}: {
  point: { lat: number; lng: number } | null;
  flyTo: { lat: number; lng: number; key: number } | null;
  onChange: (lat: number, lng: number) => void;
  onAddress: (address: string | null) => void;
  onFail: (error: unknown) => void;
}) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<google.maps.Map | null>(null);
  const handlers = useRef({ onChange, onAddress, onFail });
  const start = useRef(point ?? UYO_CENTRE);
  const [hint, setHint] = useState(true);
  useEffect(() => {
    handlers.current = { onChange, onAddress, onFail };
  }, [onChange, onAddress, onFail]);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const key = browserKey();
    if (!key || !el.current) {
      handlers.current.onFail(new Error("no_key"));
      return;
    }
    loadGoogle(key)
      .then((maps) => {
        if (cancelled || !el.current) return;
        const m = new maps.Map(el.current, {
          center: start.current,
          zoom: point ? 17 : 14,
          disableDefaultUI: true,
          zoomControl: true,
          gestureHandling: "greedy",
          clickableIcons: false,
        });
        reportUsage("dynamic_maps");
        map.current = m;
        el.current.dataset.mapProvider = "google";
        const geocoder = new maps.Geocoder();
        m.addListener("dragstart", () => setHint(false));
        m.addListener("idle", () => {
          const c = m.getCenter();
          if (!c) return;
          window.clearTimeout(timer);
          timer = window.setTimeout(() => {
            handlers.current.onChange(c.lat(), c.lng());
            reportUsage("geocoding");
            geocoder
              .geocode({ location: { lat: c.lat(), lng: c.lng() } })
              .then((res) => handlers.current.onAddress(res.results[0]?.formatted_address ?? null))
              .catch((error: unknown) => handlers.current.onFail(error));
          }, 400);
        });
      })
      .catch((error: unknown) => handlers.current.onFail(error));
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one map per screen session
  }, []);

  useEffect(() => {
    if (flyTo && map.current) {
      map.current.panTo({ lat: flyTo.lat, lng: flyTo.lng });
      map.current.setZoom(17);
    }
  }, [flyTo]);

  return (
    <div className="absolute inset-0">
      <div ref={el} className="h-full w-full" role="application" aria-label="Map. Drag the map to place the pin on your gate." />
      <div aria-hidden="true" className="pointer-events-none absolute top-1/2 left-1/2 flex -translate-x-1/2 -translate-y-full flex-col items-center">
        {hint ? <span className="mb-2 rounded-xl bg-ink px-3 py-2 text-sm font-semibold whitespace-nowrap text-white">Drag the map to place the pin</span> : null}
        <svg width="44" height="56" viewBox="0 0 44 56">
          <path d="M22 54s18-17 18-31A18 18 0 0 0 4 23c0 14 18 31 18 31z" fill="#075E54" />
          <circle cx="22" cy="22" r="7" fill="#fff" />
        </svg>
      </div>
    </div>
  );
}
