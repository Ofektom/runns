import { describe, expect, it } from "vitest";

import { GoogleUnavailable, browserKey, fallbackReason } from "@/lib/maps/google";

describe("google maps loader", () => {
  it("treats a blank key as no key", () => {
    expect(browserKey("")).toBeNull();
    expect(browserKey("  ")).toBeNull();
    expect(browserKey(undefined)).toBeNull();
    expect(browserKey(" k ")).toBe("k");
  });

  it("maps quota and auth failures to fallback reasons", () => {
    expect(fallbackReason(new Error("OVER_QUERY_LIMIT: daily"))).toBe("over_query_limit");
    expect(fallbackReason(new Error("HTTP 429"))).toBe("429");
    expect(fallbackReason(new Error("REQUEST_DENIED"))).toBe("request_denied");
    expect(fallbackReason(new GoogleUnavailable("auth_failure"))).toBe("auth_failure");
    expect(fallbackReason("weird")).toBe("error");
  });
});
