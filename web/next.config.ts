import type { NextConfig } from "next";

import { apiRewrites } from "./lib/api-rewrites";

// /api rewrite (see lib/api-rewrites.ts): production forwards to API_PROXY_TARGET, set
// for Vercel's Production environment only (the Render URL until Runns has its own
// domain); previews answer 503; local dev calls the API directly.

const nextConfig: NextConfig = {
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return apiRewrites(process.env);
  },
  // Phase 2 customer steps that no longer exist (Phase 2.1 app flow starts at /order).
  async redirects() {
    return ["/order/list", "/order/choose", "/order/review"].map((source) => ({
      source,
      destination: "/order",
      permanent: false,
    }));
  },
};

export default nextConfig;
