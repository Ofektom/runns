import { describe, expect, it } from "vitest";

import { formatSetting, parseSetting } from "@/lib/admin/setting-value";

describe("parseSetting", () => {
  it("reads numbers with separators", () => {
    expect(parseSetting("number", "2,000,000")).toEqual({ ok: true, value: 2_000_000 });
    expect(parseSetting("number", "abc").ok).toBe(false);
    expect(parseSetting("number", "").ok).toBe(false);
  });
  it("reads true and false only", () => {
    expect(parseSetting("boolean", "true")).toEqual({ ok: true, value: true });
    expect(parseSetting("boolean", "yes").ok).toBe(false);
  });
  it("keeps lists and objects apart", () => {
    expect(parseSetting("object", '{"walker": 30}')).toEqual({ ok: true, value: { walker: 30 } });
    expect(parseSetting("object", "[1]").ok).toBe(false);
    expect(parseSetting("list", "[60, 300]")).toEqual({ ok: true, value: [60, 300] });
    expect(parseSetting("list", "{bad").ok).toBe(false);
  });
  it("formats what it parses", () => {
    const shown = formatSetting("object", { walker: 3 });
    expect(parseSetting("object", shown)).toEqual({ ok: true, value: { walker: 3 } });
    expect(formatSetting("text", "07:00")).toBe("07:00");
  });
});
