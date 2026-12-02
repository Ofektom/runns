maplibre-gl-worker.mjs from maplibre-gl 6.20.0 (BSD-3-Clause, https://github.com/maplibre/maplibre-gl-js),
copied unmodified from node_modules/maplibre-gl/dist. MapLibre normally finds its worker from
the bundle's own URL, which Next.js's bundler doesn't provide as a web address, so the maps call
setWorkerUrl("/vendor/maplibre/maplibre-gl-worker.mjs"). A unit test fails if this copy differs
from the installed package: after upgrading maplibre-gl, copy the new worker here.
