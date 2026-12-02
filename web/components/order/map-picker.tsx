"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import * as maplibregl from "maplibre-gl";
import { useEffect, useRef } from "react";

const UYO = { lat: 5.0377, lng: 7.9128 };

/** A MapTiler map with a draggable pin. Loaded only when NEXT_PUBLIC_MAPTILER_KEY is set. */
export default function MapPicker({
  apiKey,
  point,
  onChange,
}: {
  apiKey: string;
  point: { lat: number; lng: number } | null;
  onChange: (lat: number, lng: number) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const marker = useRef<maplibregl.Marker | null>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const changed = useRef(onChange);
  useEffect(() => {
    changed.current = onChange;
  }, [onChange]);

  useEffect(() => {
    if (!container.current) return;
    const start = point ?? UYO;
    const instance = new maplibregl.Map({
      container: container.current,
      style: `https://api.maptiler.com/maps/streets-v2/style.json?key=${encodeURIComponent(apiKey)}`,
      center: [start.lng, start.lat],
      zoom: 14,
      attributionControl: { compact: true },
    });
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
    return () => instance.remove();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the map is created once
  }, [apiKey]);

  useEffect(() => {
    if (point && marker.current && map.current) {
      marker.current.setLngLat([point.lng, point.lat]);
      map.current.easeTo({ center: [point.lng, point.lat] });
    }
  }, [point]);

  return <div ref={container} className="h-56 w-full overflow-hidden rounded-card border border-line" aria-label="Map: drag the pin to your door" role="application" />;
}
