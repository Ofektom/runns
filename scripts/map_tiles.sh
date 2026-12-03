#!/usr/bin/env bash
# Build the self-hosted Uyo map (the fallback when OpenFreeMap is down) into map/uyo/:
#   uyo.pmtiles (Protomaps daily build, Uyo box, zooms 0-15), style.json, fonts/, sprites/.
# Needs: the `pmtiles` CLI (https://github.com/protomaps/go-pmtiles), git, node + pnpm.
# Env: MAP_PUBLIC_BASE (https URL where map/uyo/ will be served, e.g. the R2 map bucket's
#      public URL + /uyo), PROTOMAPS_BUILD (a daily build date, YYYYMMDD; default yesterday).
set -euo pipefail
cd "$(dirname "$0")/.."
: "${MAP_PUBLIC_BASE:?set MAP_PUBLIC_BASE to the public https URL of the map files}"
BUILD="${PROTOMAPS_BUILD:-$(date -u -v-1d +%Y%m%d 2>/dev/null || date -u -d yesterday +%Y%m%d)}"
OUT=map/uyo
BBOX="7.85,4.97,8.00,5.10" # the Uyo delivery zone (seed_data.ZONES), lng/lat
mkdir -p "$OUT"
pmtiles extract "https://build.protomaps.com/${BUILD}.pmtiles" "$OUT/uyo.pmtiles" --bbox="$BBOX" --maxzoom=15
tmp="$(mktemp -d)"
git clone --depth 1 https://github.com/protomaps/basemaps-assets "$tmp/assets"
rm -rf "$OUT/fonts" "$OUT/sprites"
mkdir -p "$OUT/fonts" "$OUT/sprites"
for font in "Noto Sans Regular" "Noto Sans Medium" "Noto Sans Italic"; do cp -R "$tmp/assets/fonts/$font" "$OUT/fonts/"; done
cp "$tmp/assets/sprites/v4/light"* "$OUT/sprites/"
rm -rf "$tmp"
(cd web && node scripts/build-map-style.mjs "../$OUT" "$MAP_PUBLIC_BASE")
du -sh "$OUT"
echo "Next: make map-upload, then set NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL=$MAP_PUBLIC_BASE/style.json on Vercel."
