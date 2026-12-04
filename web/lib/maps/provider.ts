"use client";

import { useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";

import { getConfig } from "@/lib/order/api";
import { browserKey, fallbackReason, reportFallback } from "@/lib/maps/google";

export type Provider = "osm" | "google";

/**
 * Which maps provider a screen uses: the setting for that kind of screen, unless there's no
 * browser key, today's map-load cap is reached, or Google failed earlier in this screen
 * session (then OpenStreetMap until the screen is left).
 */
export function useMapProvider(screen: string, kind: "location" | "tracking") {
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig, staleTime: 300_000 });
  const [failed, setFailed] = useState(false);
  const maps = config.data?.maps;
  const wanted: Provider = (kind === "location" ? maps?.provider : maps?.tracking_provider) ?? "osm";
  const capped = maps?.caps_reached.includes("dynamic_maps") ?? false;
  const provider: Provider = wanted === "google" && browserKey() && !capped && !failed ? "google" : "osm";
  const fail = useCallback(
    (error: unknown) => {
      if (failed) return;
      reportFallback(screen, fallbackReason(error));
      setFailed(true);
    },
    [failed, screen],
  );
  return { provider, ready: config.isSuccess, fail, maps, capsReached: maps?.caps_reached ?? [] };
}
