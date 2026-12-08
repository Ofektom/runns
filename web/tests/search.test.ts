import { describe, expect, it } from "vitest";

import robots from "@/app/robots";
import sitemap from "@/app/sitemap";
import { siteUrl } from "@/lib/site";

describe("search visibility", () => {
  it("uses NEXT_PUBLIC_SITE_URL, then Vercel's production domain, never localhost on Vercel", () => {
    expect(siteUrl("https://runns.kopkad.ng", "runns.vercel.app").origin).toBe("https://runns.kopkad.ng");
    expect(siteUrl(undefined, "runns.kopkad.ng").origin).toBe("https://runns.kopkad.ng");
    expect(siteUrl("", "").origin).toBe("http://localhost:3000");
  });

  it("robots.txt opens the website and closes orders, agents, admin and the API", () => {
    const r = robots();
    const rules = Array.isArray(r.rules) ? r.rules[0] : r.rules;
    expect(rules.allow).toBe("/");
    expect(rules.disallow).toEqual(expect.arrayContaining(["/order", "/o/", "/q/", "/track/", "/agent", "/admin", "/api/"]));
    expect(r.sitemap).toMatch(/\/sitemap\.xml$/);
  });

  it("sitemap.xml lists only the website pages", () => {
    const urls = sitemap().map((e) => new URL(e.url).pathname);
    expect(urls).toEqual(expect.arrayContaining(["/", "/how-it-works", "/become-an-agent", "/pricing", "/help", "/privacy", "/terms"]));
    expect(urls.some((u) => u.startsWith("/order") || u.startsWith("/o/") || u.startsWith("/admin"))).toBe(false);
  });
});
