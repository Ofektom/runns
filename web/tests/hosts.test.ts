import { describe, expect, it } from "vitest";

import { appHref, hosts, route, siteHref } from "@/lib/hosts";

const split = hosts("https://runns.ng", "https://app.runns.ng");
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
    expect(appHref("/order", split)).toBe("https://app.runns.ng/");
    expect(appHref("/order/find", split)).toBe("https://app.runns.ng/order/find");
    expect(siteHref("/privacy", split)).toBe("https://runns.ng/privacy");
  });

  it("app host: / opens the app; website pages go to the website", () => {
    expect(route("app.runns.ng", "/", "", split)).toEqual({ kind: "rewrite", path: "/order" });
    expect(route("app.runns.ng", "/order/items", "", split)).toEqual({ kind: "next" });
    expect(route("app.runns.ng", "/o/abc", "", split)).toEqual({ kind: "next" });
    expect(route("app.runns.ng", "/pricing", "?x=1", split)).toEqual({ kind: "redirect", url: "https://runns.ng/pricing?x=1" });
  });

  it("website host: app paths (old links too) go to the app", () => {
    expect(route("runns.ng", "/order", "", split)).toEqual({ kind: "redirect", url: "https://app.runns.ng/" });
    expect(route("www.runns.ng", "/o/tok", "?a=1", split)).toEqual({ kind: "redirect", url: "https://app.runns.ng/o/tok?a=1" });
    expect(route("runns.ng", "/help", "", split)).toEqual({ kind: "next" });
    expect(route("runns.ng", "/admin", "", split)).toEqual({ kind: "next" });
  });
});
