// Write the self-hosted map style (Protomaps basemap, light flavour) for the fallback map.
// Usage: node scripts/build-map-style.mjs <out-dir> <public-base-url> [name]
//   e.g. node scripts/build-map-style.mjs ../map/ng https://map.example.r2.dev/ng ng
// The style points at <base>/<name>.pmtiles (pmtiles:// protocol, registered in
// components/map/maplibre.ts) and at glyphs and sprites in the same bucket, so nothing is
// fetched from a third party at runtime.
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { layers, namedFlavor } from "@protomaps/basemaps";

const [, , outDir, base, name = "ng"] = process.argv;
if (!outDir || !base?.startsWith("https://")) {
  console.error("usage: node scripts/build-map-style.mjs <out-dir> <https public base url>");
  process.exit(2);
}
const root = base.replace(/\/+$/, "");
const flavor = { ...namedFlavor("light"), background: "#e6efe9", earth: "#eef1ee", park_a: "#d6ecdf", park_b: "#d6ecdf" };
const style = {
  version: 8,
  name: `Runns ${name} (Protomaps)`,
  glyphs: `${root}/fonts/{fontstack}/{range}.pbf`,
  sprite: `${root}/sprites/light`,
  sources: {
    protomaps: {
      type: "vector",
      url: `pmtiles://${root}/${name}.pmtiles`,
      attribution: '<a href="https://protomaps.com">Protomaps</a> © <a href="https://openstreetmap.org">OpenStreetMap</a>',
    },
  },
  layers: layers("protomaps", flavor, { lang: "en" }),
};
mkdirSync(outDir, { recursive: true });
writeFileSync(join(outDir, "style.json"), JSON.stringify(style));
console.log(`wrote ${join(outDir, "style.json")} (${style.layers.length} layers)`);
