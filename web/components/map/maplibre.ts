"use client";

/**
 * MapLibre with its worker served from a fixed address (public/vendor/maplibre), and the
 * `pmtiles://` protocol registered for the self-hosted Uyo tiles (the fallback when
 * OpenFreeMap is down). Every map component imports MapLibre from here, never from
 * "maplibre-gl" directly.
 */
import * as maplibregl from "maplibre-gl";
import { Protocol } from "pmtiles";

export const MAPLIBRE_WORKER_URL = "/vendor/maplibre/maplibre-gl-worker.mjs";

maplibregl.setWorkerUrl(MAPLIBRE_WORKER_URL);

const pmtiles = new Protocol();
maplibregl.addProtocol("pmtiles", pmtiles.tile);

export { maplibregl };
