import type { NextConfig } from "next";

// In production the browser talks to the API same-origin through this rewrite
// (API_PROXY_TARGET=https://api.runns.kopkad.ng), so the refresh cookie is first-party and
// no CORS is needed. Locally API_PROXY_TARGET is unset and the web app calls the API
// directly at NEXT_PUBLIC_API_BASE.
const apiProxyTarget = process.env.API_PROXY_TARGET?.replace(/\/$/, "");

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
    if (!apiProxyTarget) return [];
    return [{ source: "/api/:path*", destination: `${apiProxyTarget}/:path*` }];
  },
};

export default nextConfig;
