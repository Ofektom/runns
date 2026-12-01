import { describe, expect, it } from "vitest";

import { DELETE, GET, POST } from "@/app/preview-api-unavailable/route";
import { PREVIEW_API_UNAVAILABLE_PATH, apiRewrites } from "@/lib/api-rewrites";

describe("apiRewrites", () => {
  it("forwards /api to the target, without a trailing slash", () => {
    expect(apiRewrites({ API_PROXY_TARGET: "https://api.example.test/", VERCEL_ENV: "production" })).toEqual([
      { source: "/api/:path*", destination: "https://api.example.test/:path*" },
    ]);
  });

  it("sends previews without a target to the 503 route", () => {
    expect(apiRewrites({ VERCEL_ENV: "preview" })).toEqual([
      { source: "/api/:path*", destination: PREVIEW_API_UNAVAILABLE_PATH },
    ]);
    expect(apiRewrites({ VERCEL_ENV: "preview", API_PROXY_TARGET: "  " })[0].destination).toBe(
      PREVIEW_API_UNAVAILABLE_PATH,
    );
  });

  it("adds no rewrite locally", () => {
    expect(apiRewrites({})).toEqual([]);
    expect(apiRewrites({ VERCEL_ENV: "development" })).toEqual([]);
  });
});

describe("preview API route", () => {
  it.each([GET, POST, DELETE])("answers 503 problem+json with a clear message", async (handler) => {
    const res = handler();
    expect(res.status).toBe(503);
    expect(res.headers.get("content-type")).toBe("application/problem+json");
    const body = await res.json();
    expect(body.status).toBe(503);
    expect(body.detail).toMatch(/Previews show the UI only/);
  });
});
