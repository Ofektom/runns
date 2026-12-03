import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Runns",
    short_name: "Runns",
    description: "Runns agent portal: your orders, wallet and profile.",
    start_url: "/agent",
    scope: "/agent",
    display: "standalone",
    // Green, so the OS launch splash flows into the green in-app splash (spec v7).
    background_color: "#075E54",
    theme_color: "#075E54",
    icons: [
      { src: "/icons/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" },
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
