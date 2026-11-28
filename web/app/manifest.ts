import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Runns",
    short_name: "Runns",
    description: "Runns agent portal: your runs, wallet and profile.",
    start_url: "/agent",
    scope: "/agent",
    display: "standalone",
    background_color: "#F7F6F1",
    theme_color: "#075E54",
    icons: [{ src: "/icons/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" }],
  };
}
