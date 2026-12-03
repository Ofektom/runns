"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";

import { maplibregl } from "@/components/map/maplibre";
import type { MapHandle } from "@/components/map/map-view";

const MapView = dynamic(() => import("@/components/map/map-view"), { ssr: false });

type Point = { lat: number; lng: number };

/**
 * customer-tracking: only the delivery pin and (Phase 4, while the order is active) the
 * agent's live marker, joined by a dashed line. No purchase stops, no route between stops, no
 * market pins. While no agent is assigned the pin pulses ("Finding your agent").
 */
export function TrackingMap({ pin, agent, initials, finding }: { pin: Point | null; agent: Point | null; initials?: string; finding: boolean }) {
  const map = useRef<MapHandle | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const markers = useRef<{ pin?: maplibregl.Marker; agent?: maplibregl.Marker }>({});

  useEffect(() => {
    const m = map.current;
    if (!ready || !m || !pin) return;
    const pinEl = document.createElement("div");
    pinEl.innerHTML = `<span class="relative flex flex-col items-center">${finding ? '<span class="pulse-ring absolute top-3 size-6 rounded-full bg-bright/60"></span>' : ""}<svg width="36" height="46" viewBox="0 0 44 56" aria-hidden="true"><path d="M22 54s18-17 18-31A18 18 0 0 0 4 23c0 14 18 31 18 31z" fill="#17201B"/><circle cx="22" cy="22" r="7" fill="#fff"/></svg><span class="mt-1 rounded-full bg-white px-2 text-xs font-semibold">You</span></span>`;
    markers.current.pin?.remove();
    markers.current.pin = new maplibregl.Marker({ element: pinEl, anchor: "bottom" }).setLngLat([pin.lng, pin.lat]).addTo(m);
    markers.current.agent?.remove();
    if (agent) {
      const agentEl = document.createElement("div");
      agentEl.className = "flex size-12 items-center justify-center rounded-full border-4 border-white bg-avatar font-semibold text-avatar-ink shadow";
      agentEl.textContent = initials ?? "";
      markers.current.agent = new maplibregl.Marker({ element: agentEl }).setLngLat([agent.lng, agent.lat]).addTo(m);
      const line = { type: "Feature" as const, properties: {}, geometry: { type: "LineString" as const, coordinates: [[agent.lng, agent.lat], [pin.lng, pin.lat]] } };
      const source = m.getSource("agent-line") as maplibregl.GeoJSONSource | undefined;
      if (source) source.setData(line);
      else {
        m.addSource("agent-line", { type: "geojson", data: line });
        m.addLayer({ id: "agent-line", type: "line", source: "agent-line", paint: { "line-color": "#075E54", "line-width": 4, "line-dasharray": [0.5, 1.5] } });
      }
      m.fitBounds(new maplibregl.LngLatBounds([agent.lng, agent.lat], [agent.lng, agent.lat]).extend([pin.lng, pin.lat]), { padding: 80, maxZoom: 16 });
    } else {
      m.jumpTo({ center: [pin.lng, pin.lat], zoom: 15 });
    }
  }, [ready, pin, agent, initials, finding]);

  if (failed || !pin) {
    return <div aria-hidden="true" className="absolute inset-0 bg-[#e6efe9]" />;
  }
  return (
    <div className="absolute inset-0">
      <MapView
        label="Map of your delivery"
        center={pin}
        zoom={15}
        onReady={(m) => {
          map.current = m;
          setReady(true);
        }}
        onUnavailable={() => setFailed(true)}
      />
    </div>
  );
}
