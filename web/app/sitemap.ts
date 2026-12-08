import type { MetadataRoute } from "next";

import { INDEXED_PATHS, siteUrl } from "@/lib/site";

/** sitemap.xml: the website's public pages, on the site's own domain. */
export default function sitemap(): MetadataRoute.Sitemap {
  const base = siteUrl();
  return INDEXED_PATHS.map((path) => ({
    url: new URL(path, base).toString(),
    changeFrequency: "monthly",
    priority: path === "/" ? 1 : 0.6,
  }));
}
