"use client";

/// <reference types="google.maps" />
import { useEffect, useRef } from "react";

import { browserKey, loadGoogle, reportUsage } from "@/lib/maps/google";

type Point = { lat: number; lng: number };

/**
 * Tracking on Google (maps.tracking_provider = google): one map per screen session; the
 * delivery pin and the agent marker move on each poll. Failures call `onFail` (the page then
 * uses the OpenStreetMap tracking map).
 */
export function GoogleTrackingMap({ pin, agent, initials, onFail }: { pin: Point | null; agent: Point | null; initials?: string; onFail: (e: unknown) => void }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<google.maps.Map | null>(null);
  const markers = useRef<{ pin?: google.maps.Marker; agent?: google.maps.Marker }>({});
  const fail = useRef(onFail);
  useEffect(() => {
    fail.current = onFail;
  }, [onFail]);

  useEffect(() => {
    const key = browserKey();
    if (!key || !el.current || !pin) return;
    let cancelled = false;
    loadGoogle(key)
      .then((maps) => {
        if (cancelled || !el.current || map.current) return;
        map.current = new maps.Map(el.current, { center: pin, zoom: 15, disableDefaultUI: true, gestureHandling: "greedy" });
        reportUsage("dynamic_maps");
        el.current.dataset.mapProvider = "google";
        markers.current.pin = new maps.Marker({ position: pin, map: map.current, title: "You" });
      })
      .catch((error: unknown) => fail.current(error));
    return () => {
      cancelled = true;
    };
  }, [pin]);

  useEffect(() => {
    const m = map.current;
    if (!m || typeof google === "undefined") return;
    if (agent) {
      if (!markers.current.agent) {
        markers.current.agent = new google.maps.Marker({ position: agent, map: m, label: initials, title: "Your agent" });
      } else markers.current.agent.setPosition(agent);
    } else markers.current.agent?.setMap(null);
  }, [agent, initials]);

  return <div ref={el} className="absolute inset-0" role="application" aria-label="Map of your delivery" />;
}
