"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";

import { maplibregl } from "@/components/map/maplibre";
import type { MapHandle } from "@/components/map/map-view";
import type { EditorPoint } from "@/lib/admin/place-editor";

const MapView = dynamic(() => import("@/components/map/map-view"), { ssr: false });

export type MapPlace = { id: string; name: string; kind: string; hidden: boolean; geometry: Record<string, unknown> };

const EMPTY = { type: "FeatureCollection" as const, features: [] };

function placesData(places: MapPlace[]) {
  return {
    type: "FeatureCollection" as const,
    features: places.map((p) => ({
      type: "Feature" as const,
      properties: { id: p.id, name: p.name, hidden: p.hidden ? 1 : 0 },
      // The API sends GeoJSON (Point or LineString) straight from PostGIS.
      geometry: p.geometry as unknown as { type: "Point"; coordinates: [number, number] },
    })),
  };
}

function draftData(points: EditorPoint[]) {
  if (points.length < 2) return EMPTY;
  return {
    type: "FeatureCollection" as const,
    features: [{ type: "Feature" as const, properties: {}, geometry: { type: "LineString" as const, coordinates: points.map((p) => [p.lng, p.lat]) } }],
  };
}

/**
 * Every place on the OpenStreetMap map (lines for roads, dots for areas and landmarks; hidden
 * places greyed), and the place being added or edited: numbered, draggable points joined by
 * its line. Never Google (spec B1). `onUnavailable` lets the page offer typed points instead.
 */
export function PlacesMap({
  places,
  draft,
  editing,
  center,
  onAdd,
  onMove,
  onUnavailable,
}: {
  places: MapPlace[];
  draft: EditorPoint[];
  editing: boolean;
  center: { lat: number; lng: number } | null;
  onAdd: (p: EditorPoint) => void;
  onMove: (index: number, p: EditorPoint) => void;
  onUnavailable: () => void;
}) {
  const map = useRef<MapHandle | null>(null);
  const [ready, setReady] = useState(false);
  const markers = useRef<maplibregl.Marker[]>([]);
  const handlers = useRef({ onAdd, onMove, editing });
  useEffect(() => {
    handlers.current = { onAdd, onMove, editing };
  }, [onAdd, onMove, editing]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    const data = placesData(places);
    const source = m.getSource("places") as maplibregl.GeoJSONSource | undefined;
    if (source) {
      source.setData(data);
      return;
    }
    m.addSource("places", { type: "geojson", data });
    const color = ["case", ["==", ["get", "hidden"], 1], "#9aa39d", "#075E54"] as maplibregl.ExpressionSpecification;
    m.addLayer({ id: "places-lines", type: "line", source: "places", filter: ["==", ["geometry-type"], "LineString"], paint: { "line-color": color, "line-width": 3, "line-opacity": 0.7 } });
    m.addLayer({
      id: "places-dots",
      type: "circle",
      source: "places",
      filter: ["==", ["geometry-type"], "Point"],
      paint: { "circle-radius": 5, "circle-color": "#ffffff", "circle-stroke-color": color, "circle-stroke-width": 2 },
    });
    m.addSource("draft", { type: "geojson", data: EMPTY });
    m.addLayer({ id: "draft-halo", type: "line", source: "draft", paint: { "line-color": "#9be7a8", "line-width": 12, "line-opacity": 0.6 } });
    m.addLayer({ id: "draft-line", type: "line", source: "draft", paint: { "line-color": "#0b7a4b", "line-width": 4 } });
    m.on("click", (e) => {
      if (handlers.current.editing) handlers.current.onAdd({ lat: e.lngLat.lat, lng: e.lngLat.lng });
    });
  }, [ready, places]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    (m.getSource("draft") as maplibregl.GeoJSONSource | undefined)?.setData(draftData(draft));
    markers.current.forEach((mk) => mk.remove());
    markers.current = draft.map((p, i) => {
      const el = document.createElement("div");
      el.className = "flex size-8 items-center justify-center rounded-full border-[3px] border-primary bg-white text-sm font-semibold text-primary shadow";
      el.textContent = String(i + 1);
      el.setAttribute("aria-label", `Point ${i + 1}`);
      const marker = new maplibregl.Marker({ element: el, draggable: true }).setLngLat([p.lng, p.lat]).addTo(m);
      marker.on("dragend", () => {
        const at = marker.getLngLat();
        handlers.current.onMove(i, { lat: at.lat, lng: at.lng });
      });
      return marker;
    });
  }, [ready, draft]);

  useEffect(() => {
    if (ready && center) map.current?.easeTo({ center: [center.lng, center.lat], zoom: Math.max(map.current.getZoom(), 15) });
  }, [ready, center]);

  return (
    <div className="absolute inset-0" data-testid="places-map">
      <MapView
        label="Map of places in Uyo"
        center={center}
        zoom={13}
        onReady={(m) => {
          map.current = m;
          setReady(true);
        }}
        onUnavailable={onUnavailable}
      />
    </div>
  );
}
