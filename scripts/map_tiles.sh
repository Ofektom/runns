#!/usr/bin/env bash
# Build the self-hosted map (the fallback when OpenFreeMap is down) into map/$MAP_NAME/:
#   $MAP_NAME.pmtiles (Protomaps daily build, cut to MAP_BBOX), style.json, fonts/, sprites/.
# Needs: the `pmtiles` CLI (https://github.com/protomaps/go-pmtiles), git, node + pnpm.
# Env:
#   MAP_PUBLIC_BASE  https URL where map/$MAP_NAME/ is served (the R2 map bucket's public URL + /$MAP_NAME)
#   MAP_NAME         folder and file name (default "ng")
#   MAP_BBOX         west,south,east,north (default: all of Nigeria, ~1.3 GB at zoom 15)
#   MAP_MAXZOOM      default 15 (street detail for placing a pin at the gate; 14 is ~40% of the size)
#   PROTOMAPS_BUILD  a daily build date, YYYYMMDD (default yesterday)
set -euo pipefail
cd "$(dirname "$0")/.."
: "${MAP_PUBLIC_BASE:?set MAP_PUBLIC_BASE to the public https URL of the map files}"
BUILD="${PROTOMAPS_BUILD:-$(date -u -v-1d +%Y%m%d 2>/dev/null || date -u -d yesterday +%Y%m%d)}"
NAME="${MAP_NAME:-ng}"
OUT="map/$NAME"
BBOX="${MAP_BBOX:-2.66,4.24,14.70,13.90}" # Nigeria; Uyo alone is 7.85,4.97,8.00,5.10
MAXZOOM="${MAP_MAXZOOM:-15}"
mkdir -p "$OUT"
# Big areas take an hour or more; the server sometimes drops the stream, so retry from scratch.
for attempt in 1 2 3; do
  rm -f "$OUT/$NAME.pmtiles"
  if pmtiles extract "https://build.protomaps.com/${BUILD}.pmtiles" "$OUT/$NAME.pmtiles" --bbox="$BBOX" --maxzoom="$MAXZOOM"; then
    break
  fi
  [ "$attempt" = 3 ] && { echo "pmtiles extract failed 3 times" >&2; exit 1; }
  echo "extract failed (attempt $attempt), retrying in 30 s" >&2
  sleep 30
done
pmtiles show "$OUT/$NAME.pmtiles" > /dev/null # fails on a truncated archive
tmp="$(mktemp -d)"
git clone --depth 1 https://github.com/protomaps/basemaps-assets "$tmp/assets"
rm -rf "$OUT/fonts" "$OUT/sprites"
mkdir -p "$OUT/fonts" "$OUT/sprites"
for font in "Noto Sans Regular" "Noto Sans Medium" "Noto Sans Italic"; do cp -R "$tmp/assets/fonts/$font" "$OUT/fonts/"; done
cp "$tmp/assets/sprites/v4/light"* "$OUT/sprites/"
rm -rf "$tmp"
(cd web && node scripts/build-map-style.mjs "../$OUT" "$MAP_PUBLIC_BASE" "$NAME")
du -sh "$OUT"
echo "Next: MAP_NAME=$NAME make map-upload, then set NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL=$MAP_PUBLIC_BASE/style.json on Vercel."
