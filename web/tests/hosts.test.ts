import { describe, expect, it } from "vitest";

import { appHref, hosts, route, siteHref } from "@/lib/hosts";

const split = hosts("https://site.example", "https://app.site.example");
const single = hosts("https://runns.vercel.app", undefined);

describe("website and app hosts", () => {
  it("stays on one host when the app URL isn't set or is the same origin", () => {
    expect(single.split).toBe(false);
    expect(hosts("https://runns.vercel.app", "https://runns.vercel.app/").split).toBe(false);
    expect(appHref("/order", single)).toBe("/order");
    expect(siteHref("/privacy", single)).toBe("/privacy");
    expect(route("runns.vercel.app", "/order", "", single)).toEqual({ kind: "next" });
  });

  it("links across hosts when they differ", () => {
    expect(appHref("/order", split)).toBe("https://app.site.example/");
    expect(appHref("/order/find", split)).toBe("https://app.site.example/order/find");
    expect(siteHref("/privacy", split)).toBe("https://site.example/privacy");
  });

  it("app host: / opens the app; website pages go to the website", () => {
    expect(route("app.site.example", "/", "", split)).toEqual({ kind: "rewrite", path: "/order" });
    expect(route("app.site.example", "/order/items", "", split)).toEqual({ kind: "next" });
    expect(route("app.site.example", "/o/abc", "", split)).toEqual({ kind: "next" });
    expect(route("app.site.example", "/pricing", "?x=1", split)).toEqual({ kind: "redirect", url: "https://site.example/pricing?x=1" });
  });

  it("website host: app paths (old links too) go to the app", () => {
    expect(route("site.example", "/order", "", split)).toEqual({ kind: "redirect", url: "https://app.site.example/" });
    expect(route("www.site.example", "/o/tok", "?a=1", split)).toEqual({ kind: "redirect", url: "https://app.site.example/o/tok?a=1" });
    expect(route("site.example", "/help", "", split)).toEqual({ kind: "next" });
    expect(route("site.example", "/admin", "", split)).toEqual({ kind: "next" });
  });
});
