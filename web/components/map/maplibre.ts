"use client";

/**
 * MapLibre with its worker served from a fixed address (public/vendor/maplibre). Every map
 * component imports MapLibre from here, never from "maplibre-gl" directly.
 */
import * as maplibregl from "maplibre-gl";

export const MAPLIBRE_WORKER_URL = "/vendor/maplibre/maplibre-gl-worker.mjs";

maplibregl.setWorkerUrl(MAPLIBRE_WORKER_URL);

export { maplibregl };
