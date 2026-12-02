"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import { maplibregl } from "@/components/map/maplibre";
import { useEffect, useRef } from "react";

import type { PublicConfig } from "@/lib/api/types";

/** Itam and Akpan Andem on the map. Hides itself if the phone can't draw maps or tiles fail. */
export default function MarketsMap({
  styleUrl,
  markets,
  onUnavailable,
}: {
  styleUrl: string;
  markets: PublicConfig["markets"];
  onUnavailable: () => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const unavailable = useRef(onUnavailable);
  useEffect(() => {
    unavailable.current = onUnavailable;
  }, [onUnavailable]);

  useEffect(() => {
    if (!container.current || markets.length === 0) return;
    let map: maplibregl.Map;
    try {
      map = new maplibregl.Map({
        container: container.current,
        style: styleUrl,
        center: [
          markets.reduce((s, m) => s + m.lng, 0) / markets.length,
          markets.reduce((s, m) => s + m.lat, 0) / markets.length,
        ],
        zoom: 12.6,
        attributionControl: { compact: true },
        cooperativeGestures: true,
      });
    } catch {
      unavailable.current();
      return;
    }
    let loaded = false;
    const timeout = setTimeout(() => !loaded && unavailable.current(), 12_000);
    map.on("load", () => {
      loaded = true;
      clearTimeout(timeout);
    });
    map.on("error", () => !loaded && unavailable.current());
    for (const market of markets) {
      const label = document.createElement("div");
      label.className = "rounded-full bg-primary px-3 py-1 text-xs font-semibold text-white shadow-md";
      label.textContent = market.name.replace(/ Market$/, "");
      new maplibregl.Marker({ element: label, anchor: "bottom", offset: [0, -44] }).setLngLat([market.lng, market.lat]).addTo(map);
      new maplibregl.Marker({ color: "#f2b33d" }).setLngLat([market.lng, market.lat]).addTo(map);
    }
    return () => {
      clearTimeout(timeout);
      map.remove();
    };
  }, [styleUrl, markets]);

  return (
    <div
      ref={container}
      role="img"
      aria-label={`Map of Uyo showing ${markets.map((m) => m.name).join(" and ")}`}
      className="h-72 w-full overflow-hidden rounded-2xl ring-1 ring-line sm:h-80"
    />
  );
}
