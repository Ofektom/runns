"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import { maplibregl } from "@/components/map/maplibre";
import { useEffect, useRef } from "react";

const UYO = { lat: 5.0377, lng: 7.9128 };
const LOAD_TIMEOUT_MS = 12_000;

/**
 * A map with a draggable pin (MapLibre, works in every modern phone browser). Phones move the
 * map with two fingers so the page still scrolls with one; the pin drags and taps with one.
 * Calls `onUnavailable` when the phone can't draw maps (no WebGL) or the tiles don't load, so
 * the page falls back to the location button and landmark.
 */
export default function MapPicker({
  styleUrl,
  point,
  onChange,
  onUnavailable,
}: {
  styleUrl: string;
  point: { lat: number; lng: number } | null;
  onChange: (lat: number, lng: number) => void;
  onUnavailable: () => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const marker = useRef<maplibregl.Marker | null>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const changed = useRef(onChange);
  const unavailable = useRef(onUnavailable);
  useEffect(() => {
    changed.current = onChange;
    unavailable.current = onUnavailable;
  }, [onChange, onUnavailable]);

  useEffect(() => {
    if (!container.current) return;
    const start = point ?? UYO;
    let instance: maplibregl.Map;
    try {
      instance = new maplibregl.Map({
        container: container.current,
        style: styleUrl,
        center: [start.lng, start.lat],
        zoom: point ? 16 : 13,
        attributionControl: { compact: true },
        cooperativeGestures: true,
      });
    } catch {
      unavailable.current(); // no WebGL on this phone
      return;
    }
    let loaded = false;
    const timeout = setTimeout(() => {
      if (!loaded) unavailable.current();
    }, LOAD_TIMEOUT_MS);
    instance.on("load", () => {
      loaded = true;
      clearTimeout(timeout);
    });
    instance.on("error", () => {
      if (!loaded) unavailable.current(); // the style or tiles couldn't load
    });
    instance.on("webglcontextlost", () => unavailable.current());

    const pin = new maplibregl.Marker({ color: "#075e54", draggable: true }).setLngLat([start.lng, start.lat]).addTo(instance);
    pin.on("dragend", () => {
      const at = pin.getLngLat();
      changed.current(at.lat, at.lng);
    });
    instance.on("click", (event: maplibregl.MapMouseEvent) => {
      pin.setLngLat(event.lngLat);
      changed.current(event.lngLat.lat, event.lngLat.lng);
    });
    map.current = instance;
    marker.current = pin;
    return () => {
      clearTimeout(timeout);
      instance.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the map is created once per style
  }, [styleUrl]);

  useEffect(() => {
    if (point && marker.current && map.current) {
      marker.current.setLngLat([point.lng, point.lat]);
      map.current.easeTo({ center: [point.lng, point.lat], zoom: Math.max(map.current.getZoom(), 16) });
    }
  }, [point]);

  return (
    <div
      ref={container}
      className="h-64 w-full overflow-hidden rounded-card border border-line"
      aria-label="Map: tap or drag the pin to your door"
      role="application"
    />
  );
}
