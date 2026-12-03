"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import { useEffect, useRef } from "react";

import { maplibregl } from "@/components/map/maplibre";
import { mapStyles, UYO_CENTRE } from "@/lib/map";
import { cn } from "@/lib/utils";

const LOAD_TIMEOUT_MS = 8_000;

export type MapHandle = maplibregl.Map;

/**
 * One MapLibre map. Tries the primary style, then fails over to the self-hosted fallback when
 * the style or tiles don't load (OpenFreeMap has no SLA). Calls `onUnavailable` when no style
 * loads or the phone can't draw WebGL maps, so the screen can show its no-map fallback.
 * `data-map-style` tells tests which style is showing.
 */
export default function MapView({
  center,
  zoom = 15,
  interactive = true,
  className,
  onReady,
  onMoveEnd,
  onUnavailable,
  label,
}: {
  center: { lat: number; lng: number } | null;
  zoom?: number;
  interactive?: boolean;
  className?: string;
  onReady?: (map: MapHandle) => void;
  onMoveEnd?: (center: { lat: number; lng: number }) => void;
  onUnavailable?: () => void;
  label: string;
}) {
  const container = useRef<HTMLDivElement>(null);
  const handlers = useRef({ onReady, onMoveEnd, onUnavailable });
  useEffect(() => {
    handlers.current = { onReady, onMoveEnd, onUnavailable };
  }, [onReady, onMoveEnd, onUnavailable]);
  const start = useRef(center ?? UYO_CENTRE);

  useEffect(() => {
    const el = container.current;
    const styles = mapStyles();
    if (!el || !styles.length) {
      handlers.current.onUnavailable?.();
      return;
    }
    let map: maplibregl.Map;
    let index = 0;
    let loaded = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const fail = () => {
      if (loaded) return;
      clearTimeout(timer);
      index += 1;
      if (index < styles.length) {
        el.dataset.mapStyle = styles[index];
        map.setStyle(styles[index]);
        timer = setTimeout(fail, LOAD_TIMEOUT_MS);
      } else {
        el.dataset.mapStyle = "none";
        handlers.current.onUnavailable?.();
      }
    };
    try {
      map = new maplibregl.Map({
        container: el,
        style: styles[0],
        center: [start.current.lng, start.current.lat],
        zoom,
        interactive,
        attributionControl: { compact: true },
        dragRotate: false,
        pitchWithRotate: false,
      });
    } catch {
      handlers.current.onUnavailable?.(); // no WebGL on this phone
      return;
    }
    el.dataset.mapStyle = styles[0];
    map.touchZoomRotate.disableRotation();
    timer = setTimeout(fail, LOAD_TIMEOUT_MS);
    map.on("load", () => {
      loaded = true;
      clearTimeout(timer);
      el.dataset.mapReady = "true";
      handlers.current.onReady?.(map);
    });
    map.on("error", () => {
      if (!loaded) fail();
    });
    map.on("webglcontextlost", () => handlers.current.onUnavailable?.());
    map.on("moveend", () => {
      const c = map.getCenter();
      handlers.current.onMoveEnd?.({ lat: c.lat, lng: c.lng });
    });
    return () => {
      clearTimeout(timer);
      map.remove();
    };
  }, [zoom, interactive]);

  return <div ref={container} role="application" aria-label={label} className={cn("h-full w-full", className)} />;
}
